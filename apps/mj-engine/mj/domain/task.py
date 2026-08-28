"""Domain models for tasks, execution plans, and multi-step workflows."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import (
    ConversationID,
    DomainError,
    SessionID,
    StepID,
    TaskID,
    utc_now,
)
from mj.domain.enums import TaskPriority, TaskStatus, TaskStepStatus
from mj.domain.tool import ToolCall, ToolResult


class TaskStep(BaseModel):
    """An individual atomic step within a Task execution plan."""

    step_id: StepID = Field(..., min_length=1, description="Unique task step identifier")
    task_id: TaskID = Field(..., min_length=1, description="Parent task identifier")
    sequence: int = Field(..., ge=0, description="Zero-indexed execution order sequence")
    description: str = Field(..., min_length=1, description="Step description or objective")
    status: TaskStepStatus = Field(default=TaskStepStatus.PENDING, description="Current step status")
    tool_call: ToolCall | None = Field(default=None, description="Tool invocation specification if applicable")
    tool_result: ToolResult | None = Field(default=None, description="Recorded tool execution result")
    retry_count: int = Field(default=0, ge=0, description="Number of execution attempts performed")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp when step was created")
    started_at: datetime | None = Field(default=None, description="Timestamp when step execution commenced")
    completed_at: datetime | None = Field(default=None, description="Timestamp when step completed or failed")


class Task(BaseModel):
    """Core domain orchestrator Task representation."""

    task_id: TaskID = Field(..., min_length=1, description="Unique task identifier")
    session_id: SessionID = Field(default="default-session", description="Associated session identifier")
    conversation_id: ConversationID | None = Field(default=None, description="Associated conversation identifier")
    user_request: str = Field(..., min_length=1, description="Original user prompt or command requesting this task")
    status: TaskStatus = Field(default=TaskStatus.CREATED, description="Lifecycle status of the task")
    priority: TaskPriority = Field(default=TaskPriority.NORMAL, description="Scheduling priority")
    steps: list[TaskStep] = Field(default_factory=list, description="Ordered decomposition steps of the task")
    current_step_id: StepID | None = Field(default=None, description="Currently executing step identifier")
    context: dict[str, Any] = Field(default_factory=dict, description="Working memory and contextual variables")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp when task was instantiated")
    updated_at: datetime = Field(default_factory=utc_now, description="Timestamp of last task update")
    started_at: datetime | None = Field(default=None, description="Timestamp when task execution began")
    completed_at: datetime | None = Field(default=None, description="Timestamp when task terminated")
    result: Any = Field(default=None, description="Final task output summary or payload")
    error: DomainError | None = Field(default=None, description="Terminal error information if task failed")
