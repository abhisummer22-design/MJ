"""Search Query and Parameter Validator for File & Folder Search."""

import re
from typing import ClassVar

from mj.tools.system.search.errors import InvalidSearchQueryError


class SearchQueryValidator:
    """Validates, cleans, and extracts search terms, patterns, and implicit extensions."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    CONVERSATIONAL_NOISE_RE: ClassVar[list[re.Pattern[str]]] = [
        re.compile(r"\b(?:dhundho|dhundo|khojo|find|search|dikhao|batao|kahan\s+hai)\b", re.IGNORECASE),
        re.compile(r"\b(?:wali\s+file|wala\s+file|wali\s+files|wala\s+folder|wali|wala)\b", re.IGNORECASE),
        re.compile(r"\b(?:naam\s+ka\s+folder|naam\s+ki\s+file|naam\s+ka|naam\s+ki)\b", re.IGNORECASE),
        re.compile(r"\b(?:files|file|folders|folder|directory)\b", re.IGNORECASE),
        re.compile(r"\b(?:sab|sari|all)\b", re.IGNORECASE),
        re.compile(r"\b(?:ke\s+andar|mein|me|par|pe|in|on|at|inside)\b", re.IGNORECASE),
    ]

    def validate_and_clean(self, raw_query: str) -> tuple[str, str | None]:
        """Sanitize raw query string and extract clean search term and any implicit extension.

        Returns:
            Tuple of (cleaned_search_term, implicit_extension).

        Raises:
            InvalidSearchQueryError: If query is empty, too long, or contains forbidden characters.
        """
        if not raw_query or not raw_query.strip():
            raise InvalidSearchQueryError("", "Query cannot be empty.")

        text = raw_query.strip().strip("'\"`")
        if len(text) > 255:
            raise InvalidSearchQueryError(text, "Query length exceeds maximum limit of 255 characters.")

        if any(c in text for c in self.FORBIDDEN_CHARS):
            raise InvalidSearchQueryError(text, "Query contains forbidden command or redirection characters.")

        # Check for wildcard-only extension pattern like '*.pdf' or '*.xlsx'
        wildcard_ext_match = re.match(r"^\*\.([a-zA-Z0-9]+)$", text)
        if wildcard_ext_match:
            ext = f".{wildcard_ext_match.group(1).lower()}"
            return "*", ext

        # Strip conversational noise words
        cleaned = text
        for pat in self.CONVERSATIONAL_NOISE_RE:
            cleaned = pat.sub(" ", cleaned).strip()

        # Collapse whitespace
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            cleaned = text  # Fallback to original text if stripped completely

        # Detect implicit extension like 'report.pdf'
        implicit_ext = None
        ext_match = re.search(r"\.([a-zA-Z0-9]{1,10})$", cleaned)
        if ext_match and not cleaned.startswith("."):
            implicit_ext = f".{ext_match.group(1).lower()}"

        return cleaned, implicit_ext
