"""Task listing and resume endpoints (Phase 6.4 / 6.5).

Tasks are persisted as they run, so one interrupted by a Stop press or by the engine
restarting can be listed here and continued from the step it stopped at.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mj.agent.task_store import (
    RESUMABLE_STATUSES,
    StoredTaskUnreadableError,
    list_tasks,
    load_task,
    remaining_steps,
)
from mj.core.errors import InvalidRequestException, ResourceNotFoundException
from mj.security.auth import require_auth

router = APIRouter(tags=["tasks"], dependencies=[Depends(require_auth)])


class TaskStepSummary(BaseModel):
    """One step of a stored task."""

    step_id: str = Field(..., description="Step identifier")
    description: str = Field(..., description="What the step does")
    status: str = Field(..., description="Step lifecycle status")
    tool_name: str | None = Field(default=None, description="Tool the step invokes")


class TaskSummary(BaseModel):
    """A stored task and how far it got."""

    task_id: str = Field(..., description="Task identifier")
    session_id: str = Field(..., description="Owning session")
    user_request: str = Field(..., description="The request this task came from")
    status: str = Field(..., description="Task lifecycle status")
    resumable: bool = Field(..., description="Whether this task can be resumed")
    total_steps: int = Field(..., description="Number of steps in the plan")
    completed_steps: int = Field(..., description="Steps already completed")
    summary: str | None = Field(default=None, description="Latest outcome summary")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")


class TaskDetail(TaskSummary):
    """A stored task including its individual steps."""

    steps: list[TaskStepSummary] = Field(default_factory=list, description="Ordered plan steps")


class TaskListResponse(BaseModel):
    """Response payload for task listing."""

    tasks: list[TaskSummary] = Field(default_factory=list, description="Stored tasks, newest first")


class ResumeTaskResponse(BaseModel):
    """Outcome of a resume attempt."""

    task_id: str = Field(..., description="Task that was resumed")
    status: str = Field(..., description="Agent status after resuming")
    summary: str = Field(default="", description="Human-readable outcome")


def _summarize(record) -> TaskSummary:
    steps = record.steps_json or []
    completed = sum(1 for s in steps if s.get("status") == "COMPLETED")
    return TaskSummary(
        task_id=record.id,
        session_id=record.session_id,
        user_request=record.user_request,
        status=record.status,
        resumable=record.status in RESUMABLE_STATUSES,
        total_steps=len(steps),
        completed_steps=completed,
        summary=record.summary,
        created_at=record.created_at.isoformat(),
    )


@router.get("/tasks", response_model=TaskListResponse)
async def get_tasks(
    session_id: Annotated[str | None, Query(description="Filter to one session")] = None,
    resumable_only: Annotated[bool, Query(description="Only tasks that can be resumed")] = False,
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum tasks to return")] = 50,
) -> TaskListResponse:
    """List stored tasks, newest first."""
    statuses = list(RESUMABLE_STATUSES) if resumable_only else None
    records = await list_tasks(session_id=session_id, statuses=statuses, limit=limit)
    return TaskListResponse(tasks=[_summarize(record) for record in records])


@router.get("/tasks/{task_id}", response_model=TaskDetail)
async def get_task(task_id: str) -> TaskDetail:
    """Return one stored task with its individual steps."""
    records = await list_tasks(limit=200)
    record = next((r for r in records if r.id == task_id), None)
    if record is None:
        raise ResourceNotFoundException(f"Task '{task_id}' was not found.")

    base = _summarize(record)
    steps = [
        TaskStepSummary(
            step_id=str(s.get("step_id", "")),
            description=str(s.get("description", "")),
            status=str(s.get("status", "PENDING")),
            tool_name=(s.get("tool_call") or {}).get("tool_name"),
        )
        for s in (record.steps_json or [])
    ]
    return TaskDetail(**base.model_dump(), steps=steps)


@router.post("/tasks/{task_id}/resume", response_model=ResumeTaskResponse)
async def resume_task(task_id: str) -> ResumeTaskResponse:
    """Continue a paused or interrupted task from where it stopped."""
    try:
        loaded = await load_task(task_id)
    except StoredTaskUnreadableError as err:
        raise InvalidRequestException(str(err)) from err
    if loaded is None:
        raise ResourceNotFoundException(f"Task '{task_id}' was not found.")

    from mj.agent.controller import get_default_agent_controller

    result = await get_default_agent_controller().resume_task(task_id)
    return ResumeTaskResponse(
        task_id=task_id,
        status=result.status.value,
        summary=result.summary or "",
    )


@router.get("/tasks/{task_id}/remaining", response_model=dict)
async def get_remaining_steps(task_id: str) -> dict:
    """Report how many steps of a stored task still have work left."""
    try:
        loaded = await load_task(task_id)
    except StoredTaskUnreadableError as err:
        raise InvalidRequestException(str(err)) from err
    if loaded is None:
        raise ResourceNotFoundException(f"Task '{task_id}' was not found.")
    task, status = loaded
    return {"task_id": task_id, "status": status, "remaining_steps": remaining_steps(task)}
