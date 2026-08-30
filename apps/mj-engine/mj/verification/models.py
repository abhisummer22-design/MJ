"""Domain models, observations, and verification schemas (Phase 1 / Step 1.13)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import VerificationStatus


class ObservationSource(str, Enum):
    """Source provenance for verification evidence."""

    PROCESS = "PROCESS"
    WINDOW = "WINDOW"
    FILESYSTEM = "FILESYSTEM"
    HTTP = "HTTP"
    APPLICATION = "APPLICATION"
    SYSTEM = "SYSTEM"
    TOOL_RESPONSE = "TOOL_RESPONSE"
    UNKNOWN = "UNKNOWN"


class VerificationQuality(str, Enum):
    """Quality level of the verification."""
    
    EXACT = "EXACT"
    STRONG = "STRONG"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"
    FAILED = "FAILED"


class EvaluationOutcome(str, Enum):
    """Overall outcome evaluation for an executed action."""

    SUCCESS = "SUCCESS"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class Observation(BaseModel):
    """Structured evidence captured by observing system state."""

    observation_id: str = Field(..., description="Unique observation event identifier")
    task_id: str | None = Field(default=None, description="Associated Task ID")
    step_id: str | None = Field(default=None, description="Associated TaskStep ID")
    call_id: str | None = Field(default=None, description="Associated ToolCall ID")
    source: ObservationSource = Field(..., description="Evidence source type")
    data: dict[str, Any] = Field(default_factory=dict, description="Sanitized observed evidence data")
    observed_at: datetime = Field(default_factory=utc_now, description="Timestamp of observation")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Observation confidence score")


class VerificationResult(BaseModel):
    """Comparison evaluation between observed evidence and expected outcome."""

    status: VerificationStatus = Field(..., description="Verification status outcome")
    verified: bool = Field(..., description="Whether outcome was successfully verified")
    evidence: str = Field(..., description="Concise human-readable evidence summary")
    expected: str = Field(..., description="Expected system state description")
    actual: str = Field(..., description="Actual observed system state description")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Verification confidence score")
    verified_at: datetime = Field(default_factory=utc_now, description="Timestamp of verification")
    error: str | None = Field(default=None, description="Error explanation if verification failed")
    expected_state: dict[str, Any] = Field(default_factory=dict, description="Structured expected state")
    actual_state: dict[str, Any] = Field(default_factory=dict, description="Structured actual state")
    tolerance: dict[str, float] = Field(default_factory=dict, description="Per-field tolerance values used")
    duration_ms: float | None = Field(default=None, description="Verification duration")
    quality: VerificationQuality = Field(default=VerificationQuality.EXACT, description="Quality classification")
    retryable: bool = Field(default=False, description="Whether verification can be retried")
    strategy_name: str = Field(default="", description="Strategy that performed verification")


class EvaluatedResult(BaseModel):
    """Final normalized evaluation combining execution and post-condition verification."""

    outcome: EvaluationOutcome = Field(
        ..., description="Normalized action outcome: SUCCESS, PARTIAL_SUCCESS, FAILED, UNKNOWN"
    )
    verified: bool = Field(..., description="Whether action was independently verified")
    summary: str = Field(..., description="Action completion summary for response layer")
    evidence: str = Field(default="", description="Sanitized verification evidence summary")
    retryable: bool = Field(default=False, description="Whether failure may be safely retried in Step 1.14")
    user_action_required: bool = Field(default=False, description="Whether user intervention is needed")
    verification: VerificationResult | None = Field(default=None, description="Detailed verification result")
