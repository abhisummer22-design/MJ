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
    """Reconcile tasks left mid-flight or interrupted across restarts.

    Tasks that stopped with 0 completed steps never made progress and should not be
    presented as resumable unfinished tasks; they are marked FAILED with dismissed/non-notifiable
    context so they do not repeatedly surface as active notifications.
    Tasks that completed at least one step and still have pending work are marked INTERRUPTED
    so the user can choose to resume them.
    Also sweeps existing legacy INTERRUPTED and un-dismissed 0-step FAILED tasks.
    """
    try:
        from sqlalchemy.orm.attributes import flag_modified

        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            repo = TaskRepository(db)
            candidate_statuses = list(_IN_FLIGHT_STATUSES) + [
                TaskStatus.INTERRUPTED.value,
                TaskStatus.FAILED.value,
            ]
            candidates = await repo.list_by_statuses(candidate_statuses, limit=200)
            reconciled = 0
            now = datetime.now(UTC)
            for record in candidates:
                steps = record.steps_json or []
                completed_count = sum(1 for s in steps if s.get("status") == "COMPLETED")
                ctx = dict(record.context_json or {})

                if record.status in list(_IN_FLIGHT_STATUSES) + [TaskStatus.INTERRUPTED.value]:
                    if completed_count == 0:
                        record.status = TaskStatus.FAILED.value
                        record.summary = "Interrupted before completing first step."
                        record.error_message = "INTERRUPTED_BEFORE_FIRST_STEP"
                        ctx["dismissed"] = True
                        ctx["notifiable"] = False
                        record.context_json = ctx
                        flag_modified(record, "context_json")
                        record.completed_at = now
                        record.updated_at = now
                        reconciled += 1
                    elif record.status in _IN_FLIGHT_STATUSES:
                        record.status = TaskStatus.INTERRUPTED.value
                        record.summary = "Interrupted when the engine stopped; can be resumed."
                        record.updated_at = now
                        reconciled += 1
                elif record.status == TaskStatus.FAILED.value:
                    if record.error_message == "INTERRUPTED_BEFORE_FIRST_STEP" and (
                        not ctx.get("dismissed") or ctx.get("notifiable") is not False
                    ):
                        ctx["dismissed"] = True
                        ctx["notifiable"] = False
                        record.context_json = ctx
                        flag_modified(record, "context_json")
                        record.updated_at = now
                        reconciled += 1
            await db.flush()
        if reconciled:
            logger.info("Reconciled %d interrupted/in-flight task(s) after restart", reconciled)
        return reconciled
    except Exception:
        logger.warning("Failed to recover interrupted tasks", exc_info=True)
        return 0


async def get_task_record(task_id: str) -> TaskRecord | None:
    """Retrieve one raw task record by identifier."""
    try:
        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            repo = TaskRepository(db)
            return await repo.get(task_id)
    except Exception:
        logger.warning("Failed to get task record %s", task_id, exc_info=True)
        return None


async def cancel_task(task_id: str, reason: str = "Task was cancelled by user.") -> bool:
    """Explicitly mark a task as CANCELLED with terminal timestamp."""
    try:
        from sqlalchemy.orm.attributes import flag_modified

        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            repo = TaskRepository(db)
            record = await repo.get(task_id)
            if record is None:
                return False
            record.status = TaskStatus.CANCELLED.value
            record.summary = reason
            ctx = dict(record.context_json or {})
            ctx["dismissed"] = True
            ctx["notifiable"] = False
            record.context_json = ctx
            flag_modified(record, "context_json")
            record.completed_at = datetime.now(UTC)
            record.updated_at = datetime.now(UTC)
            await db.flush()
            return True
    except Exception:
        logger.warning("Failed to cancel task %s", task_id, exc_info=True)
        return False


async def dismiss_task(task_id: str) -> bool:
    """Dismiss a failed or paused task by transitioning it to CANCELLED / terminal."""
    return await cancel_task(task_id, reason="Task dismissed by user.")


async def reset_task_for_retry(task_id: str) -> Task | None:
    """Reset a failed or stopped task back to PENDING so it can be re-executed cleanly."""
    try:
        from sqlalchemy.orm.attributes import flag_modified

        from mj.persistence.database import get_db_manager

        async with get_db_manager().session() as db:
            repo = TaskRepository(db)
            record = await repo.get(task_id)
            if record is None:
                return None
            steps = []
            for s in (record.steps_json or []):
                s_copy = dict(s)
                s_copy["status"] = TaskStepStatus.PENDING.value
                s_copy.pop("tool_result", None)
                steps.append(s_copy)
            record.steps_json = steps
            flag_modified(record, "steps_json")
            ctx = dict(record.context_json or {})
            if "dismissed" in ctx:
                ctx.pop("dismissed", None)
                record.context_json = ctx
                flag_modified(record, "context_json")
            record.status = TaskStatus.RUNNING.value
            record.summary = "Retrying task..."
            record.error_message = None
            record.completed_at = None
            record.updated_at = datetime.now(UTC)
            await db.flush()
            return _to_domain(record)
    except Exception:
        logger.warning("Failed to reset task %s for retry", task_id, exc_info=True)
        return None


def remaining_steps(task: Task) -> int:
    """How many steps of this task still have work left to do."""
    return sum(1 for step in task.steps if step.status != TaskStepStatus.COMPLETED)


def _to_domain(record: TaskRecord) -> Task:
    """Rebuild the domain Task from its stored row."""
    steps = []
    for s in (record.steps_json or []):
        s_copy = dict(s)
        if not s_copy.get("task_id"):
            s_copy["task_id"] = record.id
        steps.append(s_copy)
    payload: dict[str, Any] = {
        "task_id": record.id,
        "session_id": record.session_id,
        "conversation_id": record.conversation_id,
        "user_request": record.user_request,
        "steps": steps,
        "current_step_id": record.current_step_id,
        "context": record.context_json or {},
    }
    return Task.model_validate(payload)
