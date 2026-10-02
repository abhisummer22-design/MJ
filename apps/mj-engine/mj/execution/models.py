"""Execution context and lifecycle state models for action orchestration."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import ConversationID, RequestID, SessionID, StepID, TaskID, utc_now


class ExecutionStatus(str, Enum):
    """Lifecycle status of a tool invocation inside the orchestrator."""

    PREPARING = "PREPARING"
    VALIDATING = "VALIDATING"
    AUTHORIZED = "AUTHORIZED"
    RUNNING = "RUNNING"
    RESULT_RECEIVED = "RESULT_RECEIVED"
    HANDOFF_TO_VERIFICATION = "HANDOFF_TO_VERIFICATION"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class ExecutionContext(BaseModel):
    """Encapsulates runtime parameters and provenance for tool execution."""

    request_id: RequestID = Field(default="req_default", description="Correlation request ID")
    session_id: SessionID = Field(default="session_default", description="Active session ID")
    conversation_id: ConversationID | None = Field(default=None, description="Active conversation ID")
    task_id: TaskID | None = Field(default=None, description="Parent Task ID")
    step_id: StepID | None = Field(default=None, description="Active Step ID")
    principal: str = Field(default="local_user", description="Authenticated acting identity")
    working_context: dict[str, Any] = Field(default_factory=dict, description="Scoped relevant working context")
    confirmation_id: str | None = Field(default=None, description="Approved user confirmation ID authorizing execution")
    overwrite_authorized: bool = Field(default=False, description="Whether overwrite of existing destination is authorized by user confirmation")
    timestamp: datetime = Field(default_factory=utc_now, description="Execution start timestamp")

    tool_executions: int = Field(
        default=0,
        description="Tools actually executed for this request so far, including re-executions by self-healing",
    )
    max_tool_executions: int = Field(
        default=25,
        ge=1,
        description=(
            "Hard cap on tool executions for one request. `AGENT_MAX_ITERATIONS` does not bound this: it counts "
            "planned steps, while a failed step can additionally be re-executed up to AGENT_MAX_RECOVERY_LOOPS "
            "times by self-healing, none of which increments it. So the documented bound of 10 iterations "
            "permitted up to 40 tool executions - which reads to a user as an unstoppable run."
        ),
    )

    def claim_tool_execution(self) -> bool:
        """Reserve one tool execution for this request. False when the request is out of budget.

        Counted at the point of execution rather than derived from iteration counts, so every path that
        can run a tool - the agent loop, and every self-healing strategy that re-executes a failed step -
        draws from the same budget.
        """
        if self.tool_executions >= self.max_tool_executions:
            return False
        self.tool_executions += 1
        return True

