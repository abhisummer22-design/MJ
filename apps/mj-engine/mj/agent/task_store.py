"""Saving, loading, and recovering agent tasks across interruptions and restarts.

Owns its own short database sessions, like the confirmation write in AgentLoop does:
the controller and loop run outside any request-scoped session, and a task must be
saved at points where no caller is holding one.

Every function here is best-effort. Persistence exists so an interrupted task can be
picked up again; failing to save one must never take down the task that is actually
running for the user.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from mj.core.logging import get_logger
from mj.domain.enums import TaskStatus, TaskStepStatus
from mj.domain.task import Task
from mj.persistence.models.task import TaskRecord
from mj.persistence.repositories.task_repository import TaskRepository

logger = get_logger("mj.agent.task_store")

RESUMABLE_STATUSES = (TaskStatus.PAUSED.value, TaskStatus.INTERRUPTED.value)
"""Statuses a task can be resumed from."""

# A task still recorded as in-flight belongs to a process that has since exited, so on
# the next startup it is an interruption rather than live work.
_IN_FLIGHT_STATUSES = (TaskStatus.RUNNING.value, TaskStatus.CREATED.value)


async def save_task(
    task: Task,
    status: TaskStatus | str,
    summary: str | None = None,
    error_message: str | None = None,
) -> bool:
    """Persist the task's current plan and progress. Returns whether it was saved."""
    status_value = status.value if isinstance(status, TaskStatus) else str(status)
    terminal = status_value in {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value}

    try:
        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            await TaskRepository(db).upsert(
                task_id=task.task_id,
                session_id=task.session_id,
                conversation_id=task.conversation_id,
                user_request=task.user_request,
                status=status_value,
                steps_json=[step.model_dump(mode="json") for step in task.steps],
                current_step_id=task.current_step_id,
                context_json=task.context or {},
                summary=summary,
                error_message=error_message,
                completed_at=datetime.now(UTC) if terminal else None,
            )
        return True
    except Exception:
        logger.warning("Failed to persist task %s", task.task_id, exc_info=True)
        return False


class StoredTaskUnreadableError(Exception):
    """A task row exists but its stored plan cannot be read back.

    Distinct from "no such task": the listing endpoints read raw rows and would happily
    show this task, so reporting it as missing would contradict what the user can see.
    """


async def load_task(task_id: str) -> tuple[Task, str] | None:
    """Load a persisted task back into its domain model, with its stored status.

    Returns None when there is no such task, and raises StoredTaskUnreadableError when
    the row is there but its plan will not parse.
    """
    from mj.persistence.database import get_db_manager

    try:
        async with get_db_manager().session() as db:
            record = await TaskRepository(db).get(task_id)
            if record is None:
                return None
            stored_status = record.status
            steps_count = len(record.steps_json or [])
            try:
                return _to_domain(record), stored_status
            except Exception as exc:
                logger.warning("Stored task %s has %d unreadable step(s)", task_id, steps_count, exc_info=True)
                raise StoredTaskUnreadableError(
                    f"Task '{task_id}' is stored but its saved plan could not be read."
                ) from exc
    except StoredTaskUnreadableError:
        raise
    except Exception:
        logger.warning("Failed to load task %s", task_id, exc_info=True)
        return None


async def list_tasks(
    session_id: str | None = None,
    statuses: list[str] | None = None,
    limit: int = 50,
) -> list[TaskRecord]:
    """List persisted tasks, optionally filtered by session and status."""
    try:
        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            repo = TaskRepository(db)
            if statuses:
                return await repo.list_by_statuses(statuses, session_id=session_id, limit=limit)
            return await repo.list_recent(session_id=session_id, limit=limit)
    except Exception:
        logger.warning("Failed to list tasks", exc_info=True)
        return []


async def recover_interrupted_tasks() -> int:
    """Mark tasks left mid-flight by a previous process as resumable.

    Called once at startup. Without it those rows would stay RUNNING forever and never
    be offered back to the user, which is the whole point of persisting them.
    """
    try:
        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            moved = await TaskRepository(db).mark_statuses_bulk(
                from_statuses=list(_IN_FLIGHT_STATUSES),
                to_status=TaskStatus.INTERRUPTED.value,
                summary="Interrupted when the engine stopped; can be resumed.",
            )
        if moved:
            logger.info("Marked %d interrupted task(s) as resumable after restart", moved)
        return moved
    except Exception:
        logger.warning("Failed to recover interrupted tasks", exc_info=True)
        return 0


def remaining_steps(task: Task) -> int:
    """How many steps of this task still have work left to do."""
    return sum(1 for step in task.steps if step.status != TaskStepStatus.COMPLETED)


def _to_domain(record: TaskRecord) -> Task:
    """Rebuild the domain Task from its stored row."""
    payload: dict[str, Any] = {
        "task_id": record.id,
        "session_id": record.session_id,
        "conversation_id": record.conversation_id,
        "user_request": record.user_request,
        "steps": record.steps_json or [],
        "current_step_id": record.current_step_id,
        "context": record.context_json or {},
    }
    return Task.model_validate(payload)
