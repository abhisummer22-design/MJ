"""File and folder search coordination service."""

import logging
import time
from datetime import datetime

from mj.tools.system.search.errors import (
    SearchError,
    SearchLimitInvalidError,
)
from mj.tools.system.search.models import SearchResultItem, SearchResultPayload
from mj.tools.system.search.provider import FileSearchProvider, WindowsFileSearchProvider
from mj.tools.system.search.ranking import SearchResultDeduplicator, SearchResultRanker
from mj.tools.system.search.scope_resolver import SearchScopeResolver
from mj.tools.system.search.validator import SearchQueryValidator
from mj.tools.system.search.verifier import SearchResultVerifier

logger = logging.getLogger("mj.tools.system.search.service")


class FileSearchService:
    """Master service coordinating validation, scope resolution, bounded provider search, ranking, and verification."""

    def __init__(
        self,
        provider: FileSearchProvider | None = None,
        scope_resolver: SearchScopeResolver | None = None,
        query_validator: SearchQueryValidator | None = None,
        ranker: SearchResultRanker | None = None,
        deduplicator: SearchResultDeduplicator | None = None,
        verifier: SearchResultVerifier | None = None,
    ) -> None:
        self.provider = provider or WindowsFileSearchProvider()
        self.scope_resolver = scope_resolver or SearchScopeResolver()
        self.query_validator = query_validator or SearchQueryValidator()
        self.ranker = ranker or SearchResultRanker()
        self.deduplicator = deduplicator or SearchResultDeduplicator()
        self.verifier = verifier or SearchResultVerifier()

    def _filter_by_date(
        self,
        items: list[SearchResultItem],
        created_after: str | None,
        created_before: str | None,
        modified_after: str | None,
        modified_before: str | None,
    ) -> list[SearchResultItem]:
        """Filter results based on optional date boundaries."""
        if not (created_after or created_before or modified_after or modified_before):
            return items

        def parse_dt(val: str | None) -> datetime | None:
            if not val:
                return None
            try:
                # Handle ISO strings
                return datetime.fromisoformat(val)
            except Exception:  # noqa: BLE001
                return None

        c_after = parse_dt(created_after)
        c_before = parse_dt(created_before)
        m_after = parse_dt(modified_after)
        m_before = parse_dt(modified_before)

        filtered = []
        for it in items:
            it_c = parse_dt(it.created_at) if it.created_at else None
            it_m = parse_dt(it.modified_at) if it.modified_at else None

            if c_after and (it_c is None or it_c < c_after):
                continue
            if c_before and (it_c is None or it_c > c_before):
                continue
            if m_after and (it_m is None or it_m < m_after):
                continue
            if m_before and (it_m is None or it_m > m_before):
                continue

            filtered.append(it)

        return filtered

    async def search(
        self,
        query: str,
        scope: str | None = "Downloads",
        file_type: str = "both",
        extension: str | None = None,
        limit: int = 20,
        created_after: str | None = None,
        created_before: str | None = None,
        modified_after: str | None = None,
        modified_before: str | None = None,
        timeout_seconds: float = 10.0,
        dry_run: bool = False,
    ) -> SearchResultPayload:
        """Execute a controlled, bounded, ranked, and verified filesystem search."""
        start_time = time.monotonic()

        # 1. Validate and clean query
        cleaned_query, implicit_ext = self.query_validator.validate_and_clean(query)
        effective_ext = extension or implicit_ext

        # 2. Validate Limit
        if limit < 1 or limit > 100:
            raise SearchLimitInvalidError(limit)

        # 3. Resolve search scope
        scope_label, resolved_path = self.scope_resolver.resolve_scope(scope)

        if dry_run:
            return SearchResultPayload(
                query=cleaned_query,
                scope=scope_label,
                resolved_scope_path=str(resolved_path),
                file_type=file_type,
                extension=effective_ext,
                total_matches=0,
                returned_matches=0,
                truncated=False,
                results=[],
                duration_ms=0.0,
            )

        # 4. Perform bounded search via provider
        try:
            raw_results = await self.provider.search(
                root_path=resolved_path,
                query=cleaned_query,
                file_type=file_type,
                extension=effective_ext,
                max_results=limit * 3,
                timeout_seconds=timeout_seconds,
            )
        except SearchError:
            raise
        except Exception as err:
            raise SearchError(f"Unexpected error during search execution: {err}") from err

        # 5. Apply Date Filtering
        date_filtered = self._filter_by_date(
            raw_results,
            created_after=created_after,
            created_before=created_before,
            modified_after=modified_after,
            modified_before=modified_before,
        )

        # 6. Rank Results
        ranked = self.ranker.rank(query=cleaned_query, items=date_filtered)

        # 7. Deduplicate Results
        deduped = self.deduplicator.deduplicate(ranked)

        # 8. Post-Search Verification
        verified_results = self.verifier.verify_items(deduped, filter_missing=True)

        # 9. Apply Limit and Truncation
        total_count = len(verified_results)
        truncated = total_count > limit
        final_results = verified_results[:limit]

        elapsed_ms = (time.monotonic() - start_time) * 1000.0

        return SearchResultPayload(
            query=cleaned_query,
            scope=scope_label,
            resolved_scope_path=str(resolved_path),
            file_type=file_type,
            extension=effective_ext,
            total_matches=total_count,
            returned_matches=len(final_results),
            truncated=truncated,
            results=final_results,
            duration_ms=round(elapsed_ms, 2),
        )
