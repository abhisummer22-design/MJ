"""Unit tests for NLP Input Understanding & Normalization (Phase 1 / Step 1.2)."""

import pytest

from mj.core.errors import InvalidRequestException
from mj.nlp import (
    InputType,
    LanguageCode,
    NLPService,
    NormalizedInput,
    TextNormalizer,
    UtteranceCategory,
)


@pytest.fixture
def nlp_service() -> NLPService:
    """Fixture providing initialized NLPService instance."""
    return NLPService()


# ==========================================
# 1. Text Normalization Tests
# ==========================================


def test_normalizer_whitespace_and_punctuation():
    """TextNormalizer collapses excessive whitespace and repeated punctuation."""
    normalizer = TextNormalizer()

    # Whitespace collapse
    assert normalizer.normalize("   hello    MJ   ") == "hello MJ"
    assert normalizer.normalize("Line 1\n\nLine 2\t\tLine 3") == "Line 1 Line 2 Line 3"

    # Repeated punctuation normalization
    assert normalizer.normalize("What is AI????") == "What is AI?"
    assert normalizer.normalize("Stop now!!!!") == "Stop now!"
    assert normalizer.normalize("Wait.....") == "Wait..."


def test_normalizer_empty_and_null_raises():
    """Empty or whitespace-only input raises InvalidRequestException."""
    normalizer = TextNormalizer()

    with pytest.raises(InvalidRequestException) as exc1:
        normalizer.normalize("")
    assert "cannot be empty" in str(exc1.value)

    with pytest.raises(InvalidRequestException) as exc2:
        normalizer.normalize("     ")
    assert "cannot be empty" in str(exc2.value)

    with pytest.raises(InvalidRequestException) as exc3:
        normalizer.normalize(None)
    assert "cannot be null" in str(exc3.value)


# ==========================================
# 2. English Utterance Tests
# ==========================================


def test_english_command(nlp_service: NLPService):
    """Open Notepad -> English command."""
    res = nlp_service.normalize("Open Notepad")
    assert res.raw_text == "Open Notepad"
    assert res.normalized_text == "Open Notepad"
    assert res.language == LanguageCode.EN
    assert res.is_command is True
    assert res.utterance_category == UtteranceCategory.COMMAND


def test_english_question(nlp_service: NLPService):
    """What is Python? -> English question."""
    res = nlp_service.normalize("What is Python?")
    assert res.language == LanguageCode.EN
    assert res.is_question is True
    assert res.utterance_category == UtteranceCategory.QUESTION


def test_english_conversational(nlp_service: NLPService):
    """Hello MJ -> English conversational."""
    res = nlp_service.normalize("Hello MJ")
    assert res.language == LanguageCode.EN
    assert res.is_conversational is True
    assert res.utterance_category == UtteranceCategory.CONVERSATIONAL


# ==========================================
# 3. Hindi (Devanagari) Utterance Tests
# ==========================================


def test_hindi_command(nlp_service: NLPService):
    """नोटपैड खोलो -> Hindi command."""
    res = nlp_service.normalize("  नोटपैड खोलो  ")
    assert res.raw_text == "  नोटपैड खोलो  "
    assert res.normalized_text == "नोटपैड खोलो"
    assert res.language == LanguageCode.HI
    assert res.is_command is True
    assert res.utterance_category == UtteranceCategory.COMMAND


def test_hindi_question(nlp_service: NLPService):
    """आज का मौसम क्या है? -> Hindi question."""
    res = nlp_service.normalize("आज का मौसम क्या है?")
    assert res.language == LanguageCode.HI
    assert res.is_question is True
    assert res.utterance_category == UtteranceCategory.QUESTION


def test_hindi_conversational(nlp_service: NLPService):
    """नमस्ते, तुम कैसे हो? -> Hindi conversational/question."""
    res = nlp_service.normalize("नमस्ते, तुम कैसे हो?")
    assert res.language == LanguageCode.HI
    assert res.is_conversational is True


# ==========================================
# 4. Hinglish Utterance Tests
# ==========================================


def test_hinglish_command(nlp_service: NLPService):
    """Notepad kholo / Volume kam kar do -> Hinglish command."""
    res1 = nlp_service.normalize("Notepad kholo")
    assert res1.language == LanguageCode.HINGLISH
    assert res1.is_command is True
    assert res1.utterance_category == UtteranceCategory.COMMAND

    res2 = nlp_service.normalize("Volume thoda kam kar do")
    assert res2.language == LanguageCode.HINGLISH
    assert res2.is_command is True
    assert res2.utterance_category == UtteranceCategory.COMMAND

    res3 = nlp_service.normalize("Chrome open karo")
    assert res3.language == LanguageCode.HINGLISH
    assert res3.is_command is True


def test_hinglish_conversational(nlp_service: NLPService):
    """Aaj bahut thak gaya hoon -> Hinglish conversational."""
    res = nlp_service.normalize("Aaj bahut thak gaya hoon")
    assert res.language == LanguageCode.HINGLISH
    assert res.is_conversational is True
    assert res.utterance_category == UtteranceCategory.CONVERSATIONAL


# ==========================================
# 5. Mixed & Serialization Tests
# ==========================================


def test_mixed_language_command(nlp_service: NLPService):
    """Please mera volume thoda kam kar do -> Mixed/Hinglish command."""
    res = nlp_service.normalize(
        "Please mera volume thoda kam kar do",
        request_id="req-123",
        session_id="sess-456",
        input_type=InputType.TEXT,
    )
    assert res.is_command is True
    assert res.request_id == "req-123"
    assert res.session_id == "sess-456"
    assert res.language in {LanguageCode.HINGLISH, LanguageCode.MIXED}


def test_normalized_input_serialization(nlp_service: NLPService):
    """NormalizedInput serializes and deserializes safely to JSON."""
    res = nlp_service.normalize("Open Notepad")
    json_str = res.model_dump_json()
    reloaded = NormalizedInput.model_validate_json(json_str)

    assert reloaded.raw_text == "Open Notepad"
    assert reloaded.normalized_text == "Open Notepad"
    assert reloaded.language == LanguageCode.EN
    assert reloaded.is_command is True
