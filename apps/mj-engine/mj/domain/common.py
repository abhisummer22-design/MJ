"""Common types, helpers, and base metadata structures for MJ domain."""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

# Core Type Aliases
RequestID = str
SessionID = str
ConversationID = str
TaskID = str
StepID = str
CallID = str
MemoryID = str
ConfirmationID = str


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(UTC)


class DomainError(BaseModel):
    """Structured domain error representation for tool results and execution failures."""

    code: str = Field(..., min_length=1, description="Machine-readable error code")
    message: str = Field(..., min_length=1, description="Human-readable explanation")
    details: dict[str, Any] = Field(default_factory=dict, description="Structured failure details")
    retryable: bool = Field(default=False, description="Indicates if transient retry is permitted")
    user_action_required: bool = Field(
        default=False,
        description="Indicates if human intervention is required to proceed",
    )


class ExecutionMetadata(BaseModel):
    """Correlation and execution tracing metadata."""

    request_id: RequestID | None = None
    correlation_id: str | None = None
    session_id: SessionID | None = None
    task_id: TaskID | None = None
    step_id: StepID | None = None
    call_id: CallID | None = None
    custom: dict[str, Any] = Field(default_factory=dict)
