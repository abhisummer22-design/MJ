"""Language detection module for Hindi, Hinglish, English, and mixed utterances."""

import re

from mj.nlp.constants import (
    DEVANAGARI_REGEX,
    HI_COMMAND_MARKERS,
    HI_QUESTION_MARKERS,
    HINGLISH_VOCABULARY,
    LanguageCode,
)


class LanguageDetector:
    """Deterministic, rule-based baseline language detector for EN, HI, HINGLISH, and MIXED."""

    _WORD_TOKEN_RE = re.compile(r"[a-zA-Z\u0900-\u097F]+")

    def detect(self, text: str) -> tuple[LanguageCode, float]:
        """Detect language category and return (LanguageCode, confidence)."""
        clean_text = text.strip()
        if not clean_text:
            return LanguageCode.UNKNOWN, 0.0

        tokens = [t.lower() for t in self._WORD_TOKEN_RE.findall(clean_text)]
        if not tokens:
            return LanguageCode.UNKNOWN, 0.5

        # 1. Check Devanagari characters
        devanagari_chars = len(DEVANAGARI_REGEX.findall(clean_text))
        latin_chars = sum(1 for c in clean_text if c.isascii() and c.isalpha())

        if devanagari_chars > 0 and latin_chars > 0:
            return LanguageCode.MIXED, 0.90

        if devanagari_chars > 0 and latin_chars == 0:
            return LanguageCode.HI, 0.98

        # 2. Latin Script Analysis (English vs Hinglish)
        hinglish_hits = sum(
            1 for t in tokens if t in HINGLISH_VOCABULARY or t in HI_COMMAND_MARKERS or t in HI_QUESTION_MARKERS
        )

        total_tokens = len(tokens)
        hinglish_ratio = hinglish_hits / total_tokens if total_tokens > 0 else 0.0

        if hinglish_hits > 0:
            # Contains recognizable Romanized Hindi markers
            return LanguageCode.HINGLISH, min(0.70 + (hinglish_ratio * 0.25), 0.95)

        # Default clean Latin English
        return LanguageCode.EN, 0.90
