"""Domain and DTO models for long-term memory management."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field

from mj.domain.common import MemoryID, utc_now
from mj.domain.enums import MemoryCategory


class MemorySource(str, Enum):
    """Trust hierarchy categorization for memory sources."""

    USER_EXPLICIT = "USER_EXPLICIT"
    USER_CONFIRMED = "USER_CONFIRMED"
    SYSTEM_DERIVED = "SYSTEM_DERIVED"
    IMPORTED = "IMPORTED"
    ASSISTANT_INFERRED = "ASSISTANT_INFERRED"


class MemoryStatus(str, Enum):
    """Lifecycle state of a long-term memory record."""

    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    FORGOTTEN = "FORGOTTEN"
    EXPIRED = "EXPIRED"


class MemoryCandidate(BaseModel):
    """Candidate memory proposal evaluated against policy before persistence."""

    category: MemoryCategory = Field(
        default=MemoryCategory.FACT,
        description="Functional memory category",
    )
    content: str = Field(..., min_length=1, description="Primary memory factual content")
    normalized_content: str = Field(..., min_length=1, description="Normalized representation for deduplication")
    subject_key: str | None = Field(
        default=None,
        description="Distinct conceptual slot key for conflict detection (e.g. 'preferred_browser')",
    )
    importance: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Importance score [0.0 - 1.0]. 0.9-1.0 Critical, 0.7-0.89 Important, 0.4-0.69 Useful",
    )
    source: MemorySource = Field(
        default=MemorySource.USER_EXPLICIT,
        description="Origin source category determining trust weight",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Extraction confidence score [0.0 - 1.0]",
    )
    expires_at: datetime | None = Field(default=None, description="Optional timestamp for transient expiry")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary non-sensitive context metadata")


class MemoryItem(BaseModel):
    """Strongly-typed runtime memory item DTO."""

    memory_id: MemoryID = Field(..., min_length=1, description="Unique memory record ID")
    category: MemoryCategory = Field(..., description="Memory classification category")
    content: str = Field(..., min_length=1, description="Memory content statement")
    normalized_content: str = Field(..., description="Normalized representation")
    subject_key: str | None = Field(default=None, description="Slot key for conflicts")
    importance: float = Field(..., ge=0.0, le=1.0, description="Importance score [0.0 - 1.0]")
    source: MemorySource = Field(..., description="Source trust category")
    status: MemoryStatus = Field(default=MemoryStatus.ACTIVE, description="Lifecycle status")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score [0.0 - 1.0]")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Metadata dictionary")
    created_at: datetime = Field(default_factory=utc_now, description="Creation timestamp")
    updated_at: datetime = Field(default_factory=utc_now, description="Last update timestamp")
    expires_at: datetime | None = Field(default=None, description="Expiration timestamp if temporary")


class MemorySaveOutcome(BaseModel):
    """What became of the memory one turn tried to keep.

    Saving is not a yes/no. The caller can get a newly stored record, a record folded into an
    equivalent one already held (DEDUPLICATED), nothing at all because the message never asked for
    anything to be kept (NO_MEMORY_INTENT), or one of the REJECTED_* reasons the policy layer gives.
    Every one of those is the system working correctly, and none of them is an error - `failed` is
    false for all of them, including the rejections, because refusing to keep a credential is memory
    doing its job.

    `error` is set only when the save itself broke: a database that would not write, an embedding
    model that would not load. That is the one case where a caller who is told nothing is left
    believing a working system, so it is reported instead of swallowed.
    """

    status: str = Field(
        ...,
        min_length=1,
        description="STORED, DEDUPLICATED, NO_MEMORY_INTENT, CAPTURE_DISABLED, or a REJECTED_* reason",
    )
    memory_id: str | None = Field(
        default=None,
        description="The record that was stored or updated, when the outcome produced one",
    )
    error: str | None = Field(
        default=None,
        description="Why the memory store itself failed, when it did. Absent for every ordinary outcome",
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def failed(self) -> bool:
        """Whether the memory store broke, as opposed to declining to store.

        Serialized, because the whole point of this object is that the caller can see it: a
        `REJECTED_*` reason and a broken store both arrive as a 200 with a `memory` field, and only
        this says which one it was.
        """
        return self.error is not None
