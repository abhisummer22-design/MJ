"""Domain models, agent lifecycle statuses, and final result contracts (Phase 1 / Step 1.15)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now


class AgentStatus(str, Enum):
    """Lifecycle and operational state of the continuous Agent Loop."""

    IDLE = "IDLE"
    RECEIVING_INPUT = "RECEIVING_INPUT"
    UNDERSTANDING = "UNDERSTANDING"
    REASONING = "REASONING"
    DECIDING = "DECIDING"
    AWAITING_PERMISSION = "AWAITING_PERMISSION"
    PLANNING = "PLANNING"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RECOVERING = "RECOVERING"
    WAITING_USER = "WAITING_USER"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    ABORTED = "ABORTED"


class AgentState(BaseModel):
    """Encapsulates active runtime state for a continuous agent execution run."""

    agent_run_id: str = Field(..., description="Unique run identifier")
    request_id: str = Field(default="req_default", description="Correlation Request ID")
    session_id: str = Field(default="session_default", description="Active Session ID")
    conversation_id: str | None = Field(default=None, description="Active Conversation ID")
    task_id: str | None = Field(default=None, description="Active Task ID if multi-step")
    current_step_id: str | None = Field(default=None, description="Active TaskStep ID")
    status: AgentStatus = Field(default=AgentStatus.IDLE, description="Current agent lifecycle status")
    iteration: int = Field(default=0, ge=0, description="Current iteration sequence count")
    max_iterations: int = Field(default=10, ge=1, description="Hard bound limit for iterations")
    started_at: datetime = Field(default_factory=utc_now, description="Run start timestamp")
    updated_at: datetime = Field(default_factory=utc_now, description="Last status update timestamp")
    last_result: Any = Field(default=None, description="Last successful step output")
    last_failure: str | None = Field(default=None, description="Last encountered error description")
    recovery_count: int = Field(default=0, ge=0, description="Total self-healing attempts made")
    cancellation_requested: bool = Field(default=False, description="Cancellation flag")


class AgentResult(BaseModel):
    """Structured terminal result returned by the AgentController upon completion or pause."""

    status: AgentStatus = Field(
        ..., description="Terminal status: COMPLETED, WAITING_USER, WAITING_CONFIRMATION, FAILED, CANCELLED"
    )
    task_id: str | None = Field(default=None, description="Associated Task ID")
    summary: str = Field(..., description="Concise completion or status summary for response layer")
    verified: bool = Field(default=False, description="Whether action post-conditions were verified")
    partial: bool = Field(default=False, description="Whether task partially completed")
    user_action_required: bool = Field(default=False, description="Whether user interaction or clarification is needed")
    confirmation_required: bool = Field(default=False, description="Whether user confirmation is awaiting resolution")
    error: str | None = Field(default=None, description="Error detail if run failed or aborted")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Operational metadata without secrets")
