"""Domain models for tool calls and normalized tool execution results."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import CallID, DomainError, StepID, TaskID, utc_now
from mj.domain.enums import ToolStatus, VerificationStatus


class ToolCall(BaseModel):
    """Normalized request invocation contract for a registered tool.

    Note: ToolCall represents a structured capability invocation, NOT executable script code.
    """

    call_id: CallID = Field(..., min_length=1, description="Unique tool call execution identifier")
    tool_name: str = Field(..., min_length=1, description="Registered tool name (e.g. 'system.open_application')")
    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description="JSON-serializable keyword arguments conforming to the tool's schema",
    )
    task_id: TaskID | None = Field(default=None, description="Optional associated Task ID")
    step_id: StepID | None = Field(default=None, description="Optional associated Task Step ID")
    requested_at: datetime = Field(default_factory=utc_now, description="Timestamp when invocation was requested")


class ToolResult(BaseModel):
    """Normalized outcome contract returned after tool execution and optional verification."""

    call_id: CallID = Field(..., min_length=1, description="Matching tool call identifier")
    tool_name: str = Field(..., min_length=1, description="Registered tool name")
    status: ToolStatus = Field(default=ToolStatus.SUCCESS, description="High-level execution status")
    success: bool = Field(default=True, description="Boolean indicator of successful completion")
    data: Any = Field(default=None, description="Tool execution output payload")
    error: DomainError | None = Field(default=None, description="Structured error payload upon failure")
    verification_status: VerificationStatus = Field(
        default=VerificationStatus.NOT_REQUIRED,
        description="Post-execution state verification outcome",
    )
    retryable: bool = Field(default=False, description="Whether this failure may be retried safely")
    started_at: datetime | None = Field(default=None, description="Timestamp when execution started")
    completed_at: datetime = Field(default_factory=utc_now, description="Timestamp when execution finished")
    duration_ms: float | None = Field(default=None, description="Elapsed execution wall-clock time in milliseconds")
