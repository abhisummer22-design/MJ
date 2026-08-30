"""Post-search verification engine validating disk existence and object integrity."""

from pathlib import Path

from mj.tools.system.search.models import SearchResultItem


class SearchResultVerifier:
    """Verifies that discovered filesystem paths exist on disk and match object classifications."""

    def verify_items(self, items: list[SearchResultItem], filter_missing: bool = True) -> list[SearchResultItem]:
        """Verify existence and type for candidate results.

        Args:
            items: List of candidate SearchResultItem records.
            filter_missing: If True, omit items that no longer exist on disk.

        Returns:
            List of verified SearchResultItem records.
        """
        verified_items: list[SearchResultItem] = []

        for item in items:
            p = Path(item.path)
            try:
                exists = p.exists()
                if not exists:
                    if not filter_missing:
                        verified_items.append(item.model_copy(update={"verified": False}))
                    continue

                if item.type == "file" and not p.is_file():
                    continue
                if item.type == "folder" and not p.is_dir():
                    continue

                verified_items.append(item.model_copy(update={"verified": True}))
            except (PermissionError, OSError):
                if not filter_missing:
                    verified_items.append(item.model_copy(update={"verified": False}))
                continue

        return verified_items
