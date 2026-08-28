"""Pydantic domain models for normalized NLP input representations."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import ConversationID, RequestID, SessionID, utc_now
from mj.nlp.constants import InputType, LanguageCode, UtteranceCategory


class UtteranceClassificationResult(BaseModel):
    """Result of basic utterance categorization heuristics."""

    is_question: bool = Field(default=False, description="Whether input is phrased as a question")
    is_command: bool = Field(default=False, description="Whether input contains imperative command phrasing")
    is_conversational: bool = Field(default=False, description="Whether input is conversational/social chat")
    category: UtteranceCategory = Field(
        default=UtteranceCategory.AMBIGUOUS,
        description="Resolved primary utterance category",
    )


class NormalizedInput(BaseModel):
    """Normalized structured representation of raw user utterance."""

    raw_text: str = Field(..., min_length=1, description="Original raw user input text preserved verbatim")
    normalized_text: str = Field(..., min_length=1, description="Cleaned, standardized text payload")
    language: LanguageCode = Field(
        default=LanguageCode.UNKNOWN,
        description="Detected language code (EN, HI, HINGLISH, MIXED, UNKNOWN)",
    )
    input_type: InputType = Field(default=InputType.TEXT, description="Input modality (TEXT, VOICE, SYSTEM)")
    source: str = Field(default="desktop", description="Client or origin source identifier")
    is_question: bool = Field(default=False, description="Heuristic question indicator")
    is_command: bool = Field(default=False, description="Heuristic command indicator")
    is_conversational: bool = Field(default=False, description="Heuristic conversational indicator")
    utterance_category: UtteranceCategory = Field(
        default=UtteranceCategory.AMBIGUOUS,
        description="Primary categorized utterance style",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="NLP normalization confidence [0.0 - 1.0]. Note: Confidence != Execution Permission.",
    )
    request_id: RequestID | None = Field(default=None, description="Optional request correlation ID")
    session_id: SessionID | None = Field(default=None, description="Optional session correlation ID")
    conversation_id: ConversationID | None = Field(default=None, description="Optional conversation correlation ID")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of NLP processing")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary NLP processing metadata")
