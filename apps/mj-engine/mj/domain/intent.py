"""Domain models for user intent and extracted semantic entities."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import IntentType


class IntentEntity(BaseModel):
    """Structured semantic entity extracted from user input."""

    name: str = Field(..., min_length=1, description="Entity identifier or key name")
    value: Any = Field(..., description="Parsed entity payload value")
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Entity extraction confidence score [0.0 - 1.0]",
    )


class Intent(BaseModel):
    """Parsed user intent representation with confidence and extracted entities."""

    intent_type: IntentType = Field(
        default=IntentType.UNKNOWN,
        description="Classified intent category",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Intent interpretation confidence score [0.0 - 1.0]. Note: Confidence != Execution Permission.",
    )
    entities: dict[str, Any] = Field(
        default_factory=dict,
        description="Extracted key-value entities (e.g. application name, file path, website)",
    )
    raw_text: str = Field(..., min_length=1, description="Original user prompt or speech transcription")
    source: str = Field(default="user", description="Input origin (e.g. 'user', 'system', 'voice')")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of intent extraction")
