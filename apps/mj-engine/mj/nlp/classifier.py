"""Lightweight utterance classification for question, command, and conversational styles."""

import re

from mj.nlp.constants import (
    CONVERSATIONAL_PHRASES,
    EN_COMMAND_VERBS,
    EN_QUESTION_STARTERS,
    HI_COMMAND_MARKERS,
    HI_QUESTION_MARKERS,
    LanguageCode,
    UtteranceCategory,
)
from mj.nlp.models import UtteranceClassificationResult


class UtteranceClassifier:
    """Heuristic rule-based utterance classifier for baseline input categorization."""

    _WORD_TOKEN_RE = re.compile(r"[a-zA-Z\u0900-\u097F]+")

    def classify(self, text: str, language: LanguageCode) -> UtteranceClassificationResult:
        """Classify utterance into question, command, or conversational markers."""
        lower_text = text.lower().strip()
        tokens = [t.lower() for t in self._WORD_TOKEN_RE.findall(lower_text)]

        is_question = False
        is_command = False
        is_conversational = False

        # 1. Question Detection
        if (
            "?" in lower_text
            or tokens
            and tokens[0] in EN_QUESTION_STARTERS
            or any(t in HI_QUESTION_MARKERS for t in tokens)
        ):
            is_question = True

        # 2. Conversational Detection
        if any(phrase in lower_text for phrase in CONVERSATIONAL_PHRASES) or any(
            t in {"hello", "hi", "hey", "namaste", "thanks", "bye"} for t in tokens
        ):
            is_conversational = True

        # 3. Command Detection
        if (
            tokens
            and tokens[0] in EN_COMMAND_VERBS
            or any(t in HI_COMMAND_MARKERS for t in tokens)
            or any(t in EN_COMMAND_VERBS for t in tokens)
            and not is_question
        ):
            is_command = True

        # Resolve primary category
        if is_question and not is_command:
            primary_category = UtteranceCategory.QUESTION
        elif is_command and not is_question:
            primary_category = UtteranceCategory.COMMAND
        elif is_conversational and not is_command:
            primary_category = UtteranceCategory.CONVERSATIONAL
        elif is_command:
            primary_category = UtteranceCategory.COMMAND
        elif is_question:
            primary_category = UtteranceCategory.QUESTION
        elif is_conversational:
            primary_category = UtteranceCategory.CONVERSATIONAL
        else:
            primary_category = UtteranceCategory.AMBIGUOUS

        return UtteranceClassificationResult(
            is_question=is_question,
            is_command=is_command,
            is_conversational=is_conversational,
            category=primary_category,
        )
