"""Text normalization module for cleaning and standardizing user input."""

import re
import unicodedata

from mj.core.errors import InvalidRequestException


class TextNormalizer:
    """Safe, non-destructive text normalizer for multilingual input."""

    _WHITESPACE_RE = re.compile(r"\s+")
    _REPEATED_QUESTION_RE = re.compile(r"\?{2,}")
    _REPEATED_EXCLAMATION_RE = re.compile(r"!{2,}")
    _REPEATED_DOT_RE = re.compile(r"\.{4,}")

    def normalize(self, raw_text: str) -> str:
        """Standardize whitespace and unicode while preserving semantic meaning."""
        if raw_text is None:
            raise InvalidRequestException("Input text cannot be null.")

        # 1. Unicode NFKC normalization
        normalized = unicodedata.normalize("NFKC", raw_text)

        # 2. Collapse excessive repeating punctuation
        normalized = self._REPEATED_QUESTION_RE.sub("?", normalized)
        normalized = self._REPEATED_EXCLAMATION_RE.sub("!", normalized)
        normalized = self._REPEATED_DOT_RE.sub("...", normalized)

        # 3. Collapse multiple whitespace and strip edges
        normalized = self._WHITESPACE_RE.sub(" ", normalized).strip()

        if not normalized:
            raise InvalidRequestException("Input text cannot be empty or whitespace only.")

        return normalized
