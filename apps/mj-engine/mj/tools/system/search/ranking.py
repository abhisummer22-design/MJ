"""Search Result Ranking and Deduplication Engine."""

import re
from pathlib import Path

from mj.tools.system.search.models import SearchResultItem


class SearchResultRanker:
    """Calculates deterministic relevance confidence scores and stably sorts search results."""

    def rank(self, query: str, items: list[SearchResultItem]) -> list[SearchResultItem]:
        """Score each item relative to the query and return sorted list."""
        if not items:
            return []

        q_clean = query.strip().lower()
        q_stem = Path(q_clean).stem.lower() if "." in q_clean else q_clean
        is_wildcard_ext = bool(re.match(r"^\*\.([a-zA-Z0-9]+)$", q_clean))
        wildcard_ext = f".{q_clean.split('.')[-1]}" if is_wildcard_ext else None

        scored_items: list[tuple[float, SearchResultItem]] = []

        for item in items:
            name_lower = item.name.lower()
            stem_lower = Path(item.name).stem.lower() if item.type == "file" else name_lower
            ext_lower = item.extension.lower() if item.extension else ""

            confidence = 0.50

            # 1. Exact match (full filename or folder name)
            if q_clean == name_lower:
                confidence = 1.0
            # 2. Exact base stem match (e.g. query "report" matches "report.pdf")
            elif q_clean == stem_lower or q_stem == stem_lower:
                confidence = 0.95
            # 3. Wildcard extension match (e.g. query "*.pdf" matches "report.pdf")
            elif is_wildcard_ext and wildcard_ext and ext_lower == wildcard_ext:
                confidence = 0.90
            # 4. Prefix match (name starts with query)
            elif name_lower.startswith(q_clean) or stem_lower.startswith((q_clean, q_stem)):
                confidence = 0.85
            # 5. Word boundary / substring match (name contains query)
            elif q_clean in name_lower or q_stem in stem_lower:
                confidence = 0.75
            # 6. Fallback path match
            elif q_clean in item.path.lower():
                confidence = 0.60
            else:
                confidence = 0.50

            item_copy = item.model_copy(update={"confidence": confidence})
            scored_items.append((confidence, item_copy))

        # Stably sort: confidence DESC, modified_at DESC, name ASC, path ASC
        def sort_key(entry: tuple[float, SearchResultItem]) -> tuple[float, str, str, str]:
            conf, it = entry
            mod_str = it.modified_at or ""
            return (-conf, f"-{mod_str}", it.name.lower(), it.path.lower())

        scored_items.sort(key=sort_key)
        return [it for _, it in scored_items]


class SearchResultDeduplicator:
    """Deduplicates search result records by canonical filesystem path."""

    def deduplicate(self, items: list[SearchResultItem]) -> list[SearchResultItem]:
        """Eliminate duplicate paths while preserving highest confidence score."""
        seen: dict[str, SearchResultItem] = {}

        for item in items:
            try:
                norm_key = Path(item.path).resolve().as_posix().lower()
            except Exception:  # noqa: BLE001
                norm_key = item.path.lower()

            if norm_key not in seen:
                seen[norm_key] = item
            else:
                existing = seen[norm_key]
                if item.confidence > existing.confidence:
                    seen[norm_key] = item

        return list(seen.values())
