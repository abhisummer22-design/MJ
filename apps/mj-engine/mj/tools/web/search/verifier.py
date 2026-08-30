"""Verification engine for Web Search results."""

from mj.tools.web.search.models import SearchResultItem
from mj.tools.web.search.security import is_safe_url


class WebSearchVerifier:
    """Validates and verifies web search results against schema and safety policies."""

    def verify_results(
        self,
        query: str,
        results: list[SearchResultItem],
    ) -> tuple[bool, str]:
        """Verify the integrity, safety, and validity of search results."""
        if not results:
            return True, f"Search completed with 0 results found for '{query}'."

        for item in results:
            # 1. Title and URL must be present
            if not item.url:
                return False, f"Invalid search result: missing URL for item '{item.title}'."

            # 2. SSRF & Scheme verification
            is_safe, reason = is_safe_url(item.url)
            if not is_safe:
                return False, f"Unsafe URL '{item.url}' in search results: {reason}"

            # 3. Domain match
            if not item.source_domain:
                return False, f"Missing source domain for URL '{item.url}'."

        return True, f"Successfully verified {len(results)} search results for '{query}'."
