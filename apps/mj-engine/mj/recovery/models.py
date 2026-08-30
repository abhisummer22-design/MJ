"""Domain models, plans, decisions, diagnosis, and history records for Self-Healing & Autonomous Recovery (Phase 2.14)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import RiskLevel, VerificationStatus
from mj.domain.tool import ToolResult
from mj.verification.models import EvaluatedResult, VerificationResult


class FailureClass(str, Enum):
    """Deterministic classification of action, system, and verification failures."""

    TRANSIENT = "TRANSIENT"
    TIMEOUT = "TIMEOUT"
    TEMPORARY_UNAVAILABLE = "TEMPORARY_UNAVAILABLE"
    STATE_NOT_READY = "STATE_NOT_READY"
    VERIFICATION_NOT_CONVERGED = "VERIFICATION_NOT_CONVERGED"
    STALE_STATE = "STALE_STATE"
    RESOURCE_CONTENTION = "RESOURCE_CONTENTION"
    PROVIDER_FAILURE = "PROVIDER_FAILURE"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    PERMISSION_FAILURE = "PERMISSION_FAILURE"
    PERMISSION = "PERMISSION"  # Backwards-compatible alias
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"  # Backwards-compatible alias
    POLICY_DENIED = "POLICY_DENIED"
    SECURITY_FAILURE = "SECURITY_FAILURE"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    NOT_FOUND = "NOT_FOUND"
    USER_CANCELLED = "USER_CANCELLED"
    DESTRUCTIVE_OPERATION_FAILURE = "DESTRUCTIVE_OPERATION_FAILURE"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    USER_AMBIGUITY = "USER_AMBIGUITY"
    SYSTEM_STATE = "SYSTEM_STATE"
    NETWORK = "NETWORK"
    AUTHENTICATION = "AUTHENTICATION"
    UNKNOWN = "UNKNOWN"


# Alias for clean naming
FailureCategory = FailureClass


class RecoveryStrategy(str, Enum):
    """Strategic recovery actions supported by the recovery framework."""

    REOBSERVE = "REOBSERVE"
    REFRESH_STATE = "REFRESH_STATE"
    RE_RESOLVE_TARGET = "RE_RESOLVE_TARGET"
    BOUNDED_RETRY = "BOUNDED_RETRY"
    FILE_INSPECTION = "FILE_INSPECTION"
    ALTERNATIVE = "ALTERNATIVE"
    RETRY = "RETRY"  # Backwards-compatible alias for BOUNDED_RETRY
    RETRY_WITH_ADJUSTMENT = "RETRY_WITH_ADJUSTMENT"
    ASK_USER = "ASK_USER"
    ABORT = "ABORT"


class RecoveryStatus(str, Enum):
    """Lifecycle states of a self-healing recovery process."""

    RECOVERY_NOT_REQUIRED = "RECOVERY_NOT_REQUIRED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"  # Backwards-compatible
    RECOVERY_ELIGIBLE = "RECOVERY_ELIGIBLE"
    RECOVERY_PENDING = "RECOVERY_PENDING"
    RECOVERING = "RECOVERING"
    VERIFYING_RECOVERY = "VERIFYING_RECOVERY"
    RECOVERY_WAITING_USER = "RECOVERY_WAITING_USER"
    RECOVERED = "RECOVERED"
    RECOVERY_SUCCEEDED = "RECOVERY_SUCCEEDED"  # Backwards-compatible
    RECOVERY_FAILED = "RECOVERY_FAILED"
    RECOVERY_EXHAUSTED = "RECOVERY_EXHAUSTED"
    RECOVERY_ABORTED = "RECOVERY_ABORTED"  # Backwards-compatible
    ESCALATED = "ESCALATED"
    CANCELLED = "CANCELLED"


class DiagnosisResult(BaseModel):
    """Deterministic diagnosis output produced by DiagnosisEngine."""

    failure_class: FailureClass = Field(..., description="Classified failure category")
    is_recoverable: bool = Field(default=False, description="Whether this failure is safely recoverable")
    candidate_strategies: list[RecoveryStrategy] = Field(
        default_factory=list, description="Ordered candidate recovery strategies"
    )
    recommended_strategy: RecoveryStrategy = Field(
        default=RecoveryStrategy.ABORT, description="Primary recommended recovery strategy"
    )
    requires_user: bool = Field(default=False, description="Whether user escalation is necessary")
    risk_level: RiskLevel = Field(default=RiskLevel.LOW, description="Assessed operational risk")
    is_idempotent: bool = Field(default=False, description="Whether the failed action is idempotent")
    reason: str = Field(..., min_length=1, description="Concise justification for diagnosis")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Confidence in diagnosis")


class RecoveryDecision(BaseModel):
    """Normalized decision outcome produced by policy evaluation."""

    strategy: RecoveryStrategy = Field(..., description="Chosen recovery strategy")
    reason: str = Field(..., min_length=1, description="Concise justification for strategy")
    retry_allowed: bool = Field(default=False, description="Whether an automated retry is permitted")
    alternative_tool: str | None = Field(default=None, description="Registered alternative tool if applicable")
    alternative_arguments: dict[str, Any] = Field(default_factory=dict, description="Arguments for alternative tool")
    ask_user: bool = Field(default=False, description="Whether escalation to user is required")
    user_prompt: str | None = Field(default=None, description="Structured question or explanation for user")
    abort: bool = Field(default=False, description="Whether recovery must abort immediately")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Confidence in recovery decision")
    backoff_seconds: float = Field(default=0.0, ge=0.0, description="Recommended async delay before next attempt")


class RecoveryPlan(BaseModel):
    """Concrete recovery execution plan for a failed TaskStep."""

    recovery_id: str = Field(..., description="Unique recovery process identifier")
    task_id: str | None = Field(default=None, description="Associated Task ID")
    step_id: str | None = Field(default=None, description="Associated TaskStep ID")
    failure_type: FailureClass = Field(..., description="Classified failure category")
    strategy: RecoveryStrategy = Field(..., description="Selected recovery strategy")
    reason: str = Field(..., description="Human-readable justification for this plan")
    attempt_number: int = Field(default=1, ge=1, description="Current attempt number")
    max_attempts: int = Field(default=3, ge=1, description="Maximum permitted attempts")
    alternative_tool: str | None = Field(default=None, description="Alternative tool name if selected")
    alternative_arguments: dict[str, Any] = Field(default_factory=dict, description="Arguments for alternative tool")
    requires_confirmation: bool = Field(
        default=False, description="Whether recovery action requires new user confirmation"
    )
    backoff_seconds: float = Field(default=0.0, ge=0.0, description="Delay before executing this attempt")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp when plan was generated")


class RecoveryAttempt(BaseModel):
    """Historical audit record for an executed recovery attempt."""

    attempt_id: str = Field(..., description="Unique attempt ID")
    recovery_id: str = Field(..., description="Parent recovery ID")
    attempt_number: int = Field(..., ge=1, description="Attempt sequence number")
    strategy: RecoveryStrategy = Field(..., description="Strategy employed")
    tool_name: str = Field(..., description="Tool executed in this attempt")
    failure_before: str = Field(..., description="Error code or message prior to attempt")
    result_status: str | None = Field(default=None, description="Execution outcome of attempt")
    verification_status: str | None = Field(default=None, description="Verification outcome of attempt")
    duration_ms: float | None = Field(default=None, description="Duration of recovery attempt in milliseconds")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of attempt")


class RecoveryResult(BaseModel):
    """Normalized outcome returned by an executed recovery strategy."""

    recovery_id: str = Field(..., description="Matching recovery process identifier")
    strategy: RecoveryStrategy = Field(..., description="Strategy that was executed")
    status: RecoveryStatus = Field(default=RecoveryStatus.RECOVERED, description="Final recovery status")
    success: bool = Field(default=True, description="Whether recovery succeeded")
    recovered: bool = Field(default=True, description="Whether the underlying step is fully recovered and verified")
    attempt_number: int = Field(default=1, ge=1, description="Attempt number when recovery concluded")
    reason: str = Field(default="", description="Human-readable explanation of recovery outcome")
    requires_user: bool = Field(default=False, description="Whether user escalation is required")
    retryable: bool = Field(default=False, description="Whether further recovery attempts are permitted")
    verification_status: VerificationStatus = Field(
        default=VerificationStatus.VERIFIED, description="Verification outcome after recovery"
    )
    duration_ms: float | None = Field(default=None, description="Elapsed recovery execution time in milliseconds")
    evaluated_result: EvaluatedResult | None = Field(default=None, description="Result from VerificationEngine")
    details: dict[str, Any] = Field(default_factory=dict, description="Diagnostic payload details")
