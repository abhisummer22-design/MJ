"""Central NLP service orchestrating normalization, language detection, and utterance classification."""

from functools import lru_cache

from mj.core.logging import get_logger
from mj.nlp.classifier import UtteranceClassifier
from mj.nlp.constants import InputType, LanguageCode
from mj.nlp.language import LanguageDetector
from mj.nlp.models import NormalizedInput, UtteranceClassificationResult
from mj.nlp.normalizer import TextNormalizer

logger = get_logger("mj.nlp")


class NLPService:
    """Provider-independent NLP input processing service."""

    def __init__(
        self,
        normalizer: TextNormalizer | None = None,
        language_detector: LanguageDetector | None = None,
        classifier: UtteranceClassifier | None = None,
    ) -> None:
        self.normalizer = normalizer or TextNormalizer()
        self.language_detector = language_detector or LanguageDetector()
        self.classifier = classifier or UtteranceClassifier()

    def detect_language(self, text: str) -> tuple[LanguageCode, float]:
        """Detect language of the given text."""
        return self.language_detector.detect(text)

    def classify_utterance(
        self, text: str, language: LanguageCode = LanguageCode.UNKNOWN
    ) -> UtteranceClassificationResult:
        """Classify utterance into basic question/command/conversational categories."""
        return self.classifier.classify(text, language)

    def normalize(
        self,
        raw_text: str,
        request_id: str | None = None,
        session_id: str | None = None,
        conversation_id: str | None = None,
        input_type: InputType = InputType.TEXT,
        source: str = "desktop",
    ) -> NormalizedInput:
        """Execute full NLP input normalization pipeline on raw user text."""
        # 1. Standardize and normalize text
        normalized_text = self.normalizer.normalize(raw_text)

        # 2. Detect language
        language, lang_confidence = self.detect_language(normalized_text)

        # 3. Classify utterance style
        classification = self.classify_utterance(normalized_text, language)

        # 4. Construct NormalizedInput contract
        return NormalizedInput(
            raw_text=raw_text,
            normalized_text=normalized_text,
            language=language,
            input_type=input_type,
            source=source,
            is_question=classification.is_question,
            is_command=classification.is_command,
            is_conversational=classification.is_conversational,
            utterance_category=classification.category,
            confidence=lang_confidence,
            request_id=request_id,
            session_id=session_id,
            conversation_id=conversation_id,
        )


@lru_cache
def get_nlp_service() -> NLPService:
    """Return cached singleton instance of NLPService."""
    return NLPService()
