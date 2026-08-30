"""Web Search Service orchestrating query execution, deduplication, ranking, and safety verification (Phase 2.15)."""

import asyncio
import time
from urllib.parse import urlparse, urlunparse

from mj.core.logging import get_logger
from mj.domain.common import utc_now
from mj.tools.web.search.errors import (
    WebSearchAuthError,
    WebSearchCancelledError,
    WebSearchError,
    WebSearchInvalidQueryError,
    WebSearchRateLimitError,
    WebSearchResultInvalidError,
    WebSearchSSRFBlockedError,
    WebSearchTimeoutError,
)
from mj.tools.web.search.models import (
    SafeSearchLevel,
    SearchResultItem,
    WebSearchArgs,
    WebSearchResultData,
)
from mj.tools.web.search.provider import (
    BaseSearchProvider,
    HybridWebSearchProvider,
    WebSearchProvider,
)
from mj.tools.web.search.verifier import WebSearchVerifier

logger = get_logger("mj.tools.web.search.service")


def canonicalize_url(url: str) -> str:
    """Normalize URL by lowercasing scheme & host and stripping trailing slash."""
    try:
        parsed = urlparse(url.strip())
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        # Strip default ports
        if ":80" in netloc and scheme == "http":
            netloc = netloc.replace(":80", "")
        elif ":443" in netloc and scheme == "https":
            netloc = netloc.replace(":443", "")
        path = parsed.path
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        return urlunparse((scheme, netloc, path, parsed.params, parsed.query, parsed.fragment))
    except Exception:  # noqa: BLE001
        return url.strip()


class WebSearchService:
    """Service coordinating query normalization, provider dispatch, deduplication, ranking, and verification."""

    def __init__(
        self,
        provider: BaseSearchProvider | WebSearchProvider | None = None,
        verifier: WebSearchVerifier | None = None,
        max_retries: int = 1,
        retry_delay_seconds: float = 0.5,
    ) -> None:
        self.provider = provider or HybridWebSearchProvider()
        self.verifier = verifier or WebSearchVerifier()
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel | str = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
        dry_run: bool = False,
        cancellation_event: asyncio.Event | None = None,
    ) -> WebSearchResultData:
        """Execute web search with structured output, deduplication, ranking, and verified safety."""
        start_time = time.perf_counter()

        # Cancellation check
        if cancellation_event and cancellation_event.is_set():
            raise WebSearchCancelledError(query)

        # Validate input model
        args = WebSearchArgs(
            query=query,
            max_results=max(1, min(20, max_results)),
            safe_search=SafeSearchLevel(safe_search.value if hasattr(safe_search, "value") else str(safe_search).lower()),
            domain_restriction=domain_restriction,
            language=language,
            region=region,
        )

        if dry_run:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return WebSearchResultData(
                query=args.query,
                results=[],
                total_found=0,
                provider=self.provider.name,
                execution_time_ms=round(duration_ms, 2),
                status="COMPLETED",
                verified=True,
                metadata={"dry_run": True},
            )

        raw_results: list[SearchResultItem] = []
        attempt = 0
        last_error: Exception | None = None

        while attempt <= self.max_retries:
            if cancellation_event and cancellation_event.is_set():
                raise WebSearchCancelledError(args.query)

            try:
                raw_results = await asyncio.wait_for(
                    self.provider.search(
                        query=args.query,
                        max_results=args.max_results * 2,  # Fetch slightly more to account for deduplication
                        safe_search=args.safe_search,
                        domain_restriction=args.domain_restriction,
                        language=args.language,
                        region=args.region,
                        timeout_seconds=timeout_seconds,
                    ),
                    timeout=timeout_seconds,
                )
                break  # Success
            except asyncio.CancelledError as err:
                raise WebSearchCancelledError(args.query) from err
            except TimeoutError:
                last_error = WebSearchTimeoutError(timeout_seconds)
            except (
                WebSearchInvalidQueryError,
                WebSearchAuthError,
                WebSearchSSRFBlockedError,
                WebSearchRateLimitError,
                WebSearchResultInvalidError,
            ):
                # Non-retryable errors
                raise
            except WebSearchError as err:
                last_error = err
            except Exception as err:  # noqa: BLE001
                logger.error("Web search provider error on attempt %s: %s", attempt + 1, err)
                last_error = WebSearchError(f"Search provider failure: {err}")

            attempt += 1
            if attempt <= self.max_retries:
                logger.warning(
                    "Retrying transient search provider failure (attempt %s/%s) in %ss...",
                    attempt,
                    self.max_retries,
                    self.retry_delay_seconds,
                )
                await asyncio.sleep(self.retry_delay_seconds)

        if raw_results is None or (not raw_results and last_error is not None):
            raise last_error

        # Deduplicate results by canonical URL
        seen_urls: set[str] = set()
        deduped: list[SearchResultItem] = []
        for item in raw_results:
            c_url = canonicalize_url(item.url)
            if c_url not in seen_urls:
                seen_urls.add(c_url)
                deduped.append(item)

        # Deterministic Ranking & Scoring
        ranked_results = self._rank_results(args.query, deduped)[:args.max_results]

        duration_ms = (time.perf_counter() - start_time) * 1000.0
        verified, _ = self.verifier.verify_results(args.query, ranked_results)

        return WebSearchResultData(
            query=args.query,
            results=ranked_results,
            total_found=len(ranked_results),
            provider=self.provider.name,
            execution_time_ms=round(duration_ms, 2),
            status="COMPLETED" if ranked_results else "EMPTY",
            verified=verified,
            metadata={
                "domain_restriction": args.domain_restriction,
                "language": args.language,
                "region": args.region,
            },
        )

    def _rank_results(self, query: str, items: list[SearchResultItem]) -> list[SearchResultItem]:
        """Rank results deterministically preserving provider order while scoring title and snippet matches."""
        terms = [t.lower() for t in query.split() if len(t) > 1]
        scored_items: list[SearchResultItem] = []

        for idx, item in enumerate(items, start=1):
            score = 1.0 / idx  # Base rank score (1.0, 0.5, 0.33, etc.)
            t_lower = item.title.lower()
            s_lower = item.snippet.lower()

            for term in terms:
                if term in t_lower:
                    score += 0.25
                if term in s_lower:
                    score += 0.10

            scored_items.append(
                SearchResultItem(
                    title=item.title,
                    url=item.url,
                    snippet=item.snippet,
                    source_domain=item.source_domain,
                    rank=idx,
                    score=round(score, 3),
                    published_at=item.published_at,
                    retrieved_at=item.retrieved_at or utc_now(),
                )
            )

        return scored_items
