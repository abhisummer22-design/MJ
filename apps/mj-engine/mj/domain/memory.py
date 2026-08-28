"""Domain model for structured long-term user facts and preference memories."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import MemoryID, utc_now
from mj.domain.enums import MemoryCategory


class Memory(BaseModel):
    """Structured long-term memory record for user preferences and context."""

    memory_id: MemoryID = Field(..., min_length=1, description="Unique memory identifier")
    category: MemoryCategory = Field(
        default=MemoryCategory.FACT,
        description="Functional memory category classification",
    )
    content: str = Field(..., min_length=1, description="Text statement or factual representation")
    importance: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Relative importance score [0.0 - 1.0]",
    )
    source: str = Field(
        default="user_interaction",
        description="Origin of the memory (e.g. 'user_explicit', 'orchestrator_inferred')",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Validity confidence score [0.0 - 1.0]",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Supplementary contextual metadata (no secrets)",
    )
    created_at: datetime = Field(default_factory=utc_now, description="Creation timestamp")
    updated_at: datetime = Field(default_factory=utc_now, description="Last update timestamp")
    expires_at: datetime | None = Field(default=None, description="Optional expiry timestamp for transient memory")
