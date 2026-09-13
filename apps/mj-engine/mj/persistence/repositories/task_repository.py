"""Repository for persisting agent tasks and their execution plans."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.task import TaskRecord, utc_now


class TaskRepository:
    """Repository operations for TaskRecord entities in SQLite."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upsert(
        self,
        task_id: str,
        session_id: str,
        user_request: str,
        status: str,
        steps_json: list[dict[str, Any]],
        conversation_id: str | None = None,
        current_step_id: str | None = None,
        context_json: dict[str, Any] | None = None,
        summary: str | None = None,
        error_message: str | None = None,
        completed_at: datetime | None = None,
    ) -> TaskRecord:
        """Insert the task or overwrite the existing row with this newer state."""
        record = await self.get(task_id)
        if record is None:
            record = TaskRecord(id=task_id)
            self.db.add(record)

        record.session_id = session_id
        record.conversation_id = conversation_id
        record.user_request = user_request
        record.status = status.upper().strip()
        record.steps_json = steps_json
        record.current_step_id = current_step_id
        record.context_json = context_json or {}
        record.summary = summary
        record.error_message = error_message
        record.completed_at = completed_at
        record.updated_at = utc_now()

        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def get(self, task_id: str) -> TaskRecord | None:
        """Retrieve one task by its identifier."""
        result = await self.db.execute(select(TaskRecord).where(TaskRecord.id == task_id))
        return result.scalar_one_or_none()

    async def list_by_statuses(
        self,
        statuses: list[str],
        session_id: str | None = None,
        limit: int = 50,
    ) -> list[TaskRecord]:
        """List tasks in any of the given statuses, newest first."""
        stmt = select(TaskRecord).where(TaskRecord.status.in_([s.upper() for s in statuses]))
        if session_id:
            stmt = stmt.where(TaskRecord.session_id == session_id)
        stmt = stmt.order_by(TaskRecord.created_at.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_recent(self, session_id: str | None = None, limit: int = 50) -> list[TaskRecord]:
        """List the most recent tasks regardless of status."""
        stmt = select(TaskRecord)
        if session_id:
            stmt = stmt.where(TaskRecord.session_id == session_id)
        stmt = stmt.order_by(TaskRecord.created_at.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def mark_status(
        self,
        task_id: str,
        status: str,
        summary: str | None = None,
        error_message: str | None = None,
        completed_at: datetime | None = None,
    ) -> bool:
        """Set the status of one task, leaving its plan untouched."""
        record = await self.get(task_id)
        if record is None:
            return False
        normalized_status = status.upper().strip()
        record.status = normalized_status
        if summary is not None:
            record.summary = summary
        if error_message is not None:
            record.error_message = error_message
        if completed_at is not None:
            record.completed_at = completed_at
        elif normalized_status in {"COMPLETED", "FAILED", "CANCELLED"} and record.completed_at is None:
            record.completed_at = utc_now()
        record.updated_at = utc_now()
        await self.db.flush()
        return True

    async def mark_statuses_bulk(self, from_statuses: list[str], to_status: str, summary: str) -> int:
        """Move every task in `from_statuses` to `to_status`, returning how many moved.

        Used at startup: a task still marked as running belongs to a process that no
        longer exists, so it can only be an interruption, never live work.
        """
        stmt = select(TaskRecord).where(TaskRecord.status.in_([s.upper() for s in from_statuses]))
        result = await self.db.execute(stmt)
        records = list(result.scalars().all())
        if not records:
            return 0

        await self.db.execute(
            update(TaskRecord)
            .where(TaskRecord.id.in_([r.id for r in records]))
            .values(status=to_status.upper(), summary=summary, updated_at=datetime.now(UTC))
        )
        await self.db.flush()
        return len(records)

    async def delete(self, task_id: str) -> bool:
        """Permanently remove one task."""
        record = await self.get(task_id)
        if record is None:
            return False
        await self.db.delete(record)
        await self.db.flush()
        return True
