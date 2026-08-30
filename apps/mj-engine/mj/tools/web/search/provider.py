"""Web search providers with real multi-strategy DuckDuckGo & Wikipedia querying (Phase 2.15)."""

import asyncio
import re
import urllib.parse
from abc import ABC, abstractmethod
from typing import Any, Protocol, runtime_checkable

import httpx

try:
    import lxml.html
except ImportError:
    lxml = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

from mj.core.logging import get_logger
from mj.domain.common import utc_now
from mj.tools.web.search.errors import (
    WebSearchAuthError,
    WebSearchInvalidQueryError,
    WebSearchProviderUnavailableError,
    WebSearchRateLimitError,
    WebSearchTimeoutError,
)
from mj.tools.web.search.models import (
    SafeSearchLevel,
    SearchResultItem,
)
from mj.tools.web.search.security import extract_domain, is_safe_url

logger = get_logger("mj.tools.web.search.provider")


@runtime_checkable
class WebSearchProvider(Protocol):
    """Protocol contract for provider-independent web search."""

    name: str

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        """Execute web search query and return ranked, safety-checked results."""
        ...


class BaseSearchProvider(ABC):
    """Abstract base class contract for web search providers."""

    name: str = "base"

    @abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        """Execute web search query and return ranked, safety-checked results."""
        ...


class DuckDuckGoSearchProvider(BaseSearchProvider):
    """Real DuckDuckGo search provider with async HTML scraping and resilient library fallback."""

    name: str = "duckduckgo"

    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        """Execute DuckDuckGo search with structured result extraction."""
        clean_query = query.strip()
        if not clean_query:
            raise WebSearchInvalidQueryError(query, "Search query is empty.")

        # Apply domain restriction if provided
        effective_query = clean_query
        if domain_restriction:
            domain_clean = domain_restriction.strip().lower()
            if f"site:{domain_clean}" not in effective_query.lower():
                effective_query = f"site:{domain_clean} {effective_query}"

        # 1. Primary Strategy: DuckDuckGo HTML Endpoint via async httpx
        try:
            results = await self._search_html_endpoint(
                effective_query=effective_query,
                max_results=max_results,
                safe_search=safe_search,
                language=language,
                region=region,
                timeout_seconds=timeout_seconds,
            )
            if results:
                return results
        except (WebSearchRateLimitError, WebSearchInvalidQueryError, WebSearchAuthError):
            raise
        except Exception as err:  # noqa: BLE001
            logger.warning("DuckDuckGo HTML query failed (%s), attempting DDGS library fallback...", err)

        # 2. Fallback Strategy: duckduckgo_search library
        try:
            results = await self._search_ddgs_library(
                effective_query=effective_query,
                max_results=max_results,
                safe_search=safe_search,
                language=language,
                region=region,
                timeout_seconds=timeout_seconds,
            )
            if results:
                return results
        except Exception as err:  # noqa: BLE001
            logger.warning("DuckDuckGo DDGS library query failed: %s", err)

        return []

    async def _search_html_endpoint(
        self,
        effective_query: str,
        max_results: int,
        safe_search: SafeSearchLevel,
        language: str | None,
        region: str | None,
        timeout_seconds: float,
    ) -> list[SearchResultItem]:
        """Query DuckDuckGo HTML endpoint and parse structured results."""
        kp_val = "-1"
        if safe_search == SafeSearchLevel.STRICT:
            kp_val = "1"
        elif safe_search == SafeSearchLevel.OFF:
            kp_val = "-2"

        kl_val = region or "us-en"
        if language and not region:
            kl_val = f"{language}-en" if language != "en" else "us-en"

        headers = {
            "User-Agent": self.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

        data = {
            "q": effective_query,
            "b": "",
            "kl": kl_val,
            "kp": kp_val,
        }

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
                resp = await client.post("https://html.duckduckgo.com/html/", data=data, headers=headers)

                if resp.status_code == 429:
                    raise WebSearchRateLimitError(provider=self.name)
                if resp.status_code in {401, 403}:
                    raise WebSearchAuthError(provider=self.name, reason=f"HTTP status {resp.status_code}")
                if resp.status_code != 200:
                    raise WebSearchProviderUnavailableError(self.name, f"HTTP status {resp.status_code}")

                return self._parse_html_results(resp.text, max_results)

        except httpx.TimeoutException as err:
            raise WebSearchTimeoutError(timeout_seconds) from err
        except httpx.RequestError as err:
            raise WebSearchProviderUnavailableError(self.name, f"Network request error: {err}") from err

    def _parse_html_results(self, html_text: str, max_results: int) -> list[SearchResultItem]:
        """Parse HTML elements into validated SearchResultItems."""
        items: list[SearchResultItem] = []
        rank = 1
        now = utc_now()

        if BeautifulSoup is not None:
            soup = BeautifulSoup(html_text, "html.parser")
            for res in soup.select(".result"):
                if len(items) >= max_results:
                    break

                title_elem = res.select_one(".result__title a")
                snippet_elem = res.select_one(".result__snippet")
                if not title_elem:
                    continue

                raw_title = title_elem.get_text(strip=True)
                raw_href = title_elem.get("href", "")
                raw_snippet = snippet_elem.get_text(strip=True) if snippet_elem else ""

                actual_url = self._unwrap_ddg_url(raw_href)
                is_safe, reason = is_safe_url(actual_url)
                if not is_safe:
                    logger.debug("Skipping unsafe search result URL '%s': %s", actual_url, reason)
                    continue

                domain = extract_domain(actual_url)
                items.append(
                    SearchResultItem(
                        title=raw_title or domain,
                        url=actual_url,
                        snippet=raw_snippet,
                        source_domain=domain,
                        rank=rank,
                        retrieved_at=now,
                    )
                )
                rank += 1
        elif lxml is not None:
            tree = lxml.html.fromstring(html_text)
            for res in tree.xpath('//div[contains(@class, "result ")]'):
                if len(items) >= max_results:
                    break
                links = res.xpath('.//a[contains(@class, "result__url")]')
                titles = res.xpath('.//h2//a')
                snippets = res.xpath('.//a[contains(@class, "result__snippet")]')
                if not links and not titles:
                    continue

                target_link = titles[0] if titles else links[0]
                raw_title = "".join(target_link.xpath(".//text()")).strip()
                raw_href = target_link.get("href", "")
                raw_snippet = "".join(snippets[0].xpath(".//text()")).strip() if snippets else ""

                actual_url = self._unwrap_ddg_url(raw_href)
                is_safe, _ = is_safe_url(actual_url)
                if not is_safe:
                    continue

                domain = extract_domain(actual_url)
                items.append(
                    SearchResultItem(
                        title=raw_title or domain,
                        url=actual_url,
                        snippet=raw_snippet,
                        source_domain=domain,
                        rank=rank,
                        retrieved_at=now,
                    )
                )
                rank += 1
        else:
            links = re.findall(r'<a[^>]+class="[^"]*result__url[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html_text)
            for raw_href, raw_title in links:
                if len(items) >= max_results:
                    break
                clean_title = re.sub(r"<[^>]+>", "", raw_title).strip()
                actual_url = self._unwrap_ddg_url(raw_href)
                is_safe, _ = is_safe_url(actual_url)
                if not is_safe:
                    continue

                domain = extract_domain(actual_url)
                items.append(
                    SearchResultItem(
                        title=clean_title or domain,
                        url=actual_url,
                        snippet="",
                        source_domain=domain,
                        rank=rank,
                        retrieved_at=now,
                    )
                )
                rank += 1

        return items

    def _unwrap_ddg_url(self, raw_href: str) -> str:
        """Unwrap redirect URL from DuckDuckGo format."""
        if "uddg=" in raw_href:
            parsed_qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw_href).query)
            return parsed_qs.get("uddg", [raw_href])[0]
        if raw_href.startswith("//"):
            return f"https:{raw_href}"
        return raw_href

    async def _search_ddgs_library(
        self,
        effective_query: str,
        max_results: int,
        safe_search: SafeSearchLevel,
        language: str | None,
        region: str | None,
        timeout_seconds: float,
    ) -> list[SearchResultItem]:
        """Fallback querying through duckduckgo_search library."""
        def sync_call() -> list[dict[str, Any]]:
            try:
                from duckduckgo_search import DDGS
                with DDGS(timeout=timeout_seconds) as ddgs:
                    return list(ddgs.text(
                        keywords=effective_query,
                        max_results=max_results,
                        safesearch=safe_search.value,
                        region=region or "wt-wt",
                    ))
            except Exception as e:  # noqa: BLE001
                logger.debug("DDGS sync_call error: %s", e)
                return []

        raw_results = await asyncio.to_thread(sync_call)
        items: list[SearchResultItem] = []
        rank = 1
        now = utc_now()

        for r in raw_results:
            if len(items) >= max_results:
                break

            title = r.get("title", "").strip()
            url = r.get("href", "").strip()
            body = r.get("body", "").strip()

            is_safe, _ = is_safe_url(url)
            if not is_safe or not url:
                continue

            domain = extract_domain(url)
            items.append(
                SearchResultItem(
                    title=title or domain,
                    url=url,
                    snippet=body,
                    source_domain=domain,
                    rank=rank,
                    retrieved_at=now,
                )
            )
            rank += 1

        return items


class WikipediaSearchProvider(BaseSearchProvider):
    """Real OpenSearch provider querying Wikimedia knowledge and technical documentation."""

    name: str = "wikipedia_opensearch"

    USER_AGENT = "MJ-Personal-AI-Assistant/1.0 (https://github.com/mj-assistant)"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        """Query Wikimedia OpenSearch API."""
        clean_query = query.strip()
        if not clean_query:
            raise WebSearchInvalidQueryError(query, "Search query is empty.")

        lang = language or "en"
        endpoint = f"https://{lang}.wikipedia.org/w/api.php"
        headers = {"User-Agent": self.USER_AGENT}
        params = {
            "action": "opensearch",
            "search": clean_query,
            "limit": str(max(1, min(20, max_results))),
            "namespace": "0",
            "format": "json",
        }

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
                resp = await client.get(endpoint, params=params, headers=headers)
                if resp.status_code != 200:
                    raise WebSearchProviderUnavailableError(self.name, f"HTTP status {resp.status_code}")

                data = resp.json()
                if not isinstance(data, list) or len(data) < 4:
                    return []

                titles = data[1]
                snippets = data[2]
                urls = data[3]

                items: list[SearchResultItem] = []
                now = utc_now()

                for rank, (title, snippet, url) in enumerate(zip(titles, snippets, urls), start=1):
                    is_safe, _ = is_safe_url(url)
                    if not is_safe:
                        continue

                    domain = extract_domain(url)
                    items.append(
                        SearchResultItem(
                            title=title,
                            url=url,
                            snippet=snippet or f"Information and documentation regarding {title}.",
                            source_domain=domain,
                            rank=rank,
                            retrieved_at=now,
                        )
                    )
                return items
        except httpx.TimeoutException as err:
            raise WebSearchTimeoutError(timeout_seconds) from err
        except Exception as err:
            logger.warning("Wikipedia OpenSearch provider error: %s", err)
            raise WebSearchProviderUnavailableError(self.name, str(err)) from err


class HybridWebSearchProvider(BaseSearchProvider):
    """High-resilience composite provider orchestrating DuckDuckGo primary with Wikipedia fallback."""

    name: str = "hybrid_web_search"

    def __init__(
        self,
        primary: BaseSearchProvider | None = None,
        fallback: BaseSearchProvider | None = None,
    ) -> None:
        self.primary = primary or DuckDuckGoSearchProvider()
        self.fallback = fallback or WikipediaSearchProvider()

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        """Execute search with automatic transparent failover."""
        try:
            results = await self.primary.search(
                query=query,
                max_results=max_results,
                safe_search=safe_search,
                domain_restriction=domain_restriction,
                language=language,
                region=region,
                timeout_seconds=timeout_seconds,
            )
            if results:
                return results
        except Exception as err:  # noqa: BLE001
            logger.info("Primary provider '%s' failed (%s); trying fallback '%s'...", self.primary.name, err, self.fallback.name)

        # Fallback to secondary knowledge provider
        return await self.fallback.search(
            query=query,
            max_results=max_results,
            safe_search=safe_search,
            domain_restriction=domain_restriction,
            language=language,
            region=region,
            timeout_seconds=timeout_seconds,
        )
