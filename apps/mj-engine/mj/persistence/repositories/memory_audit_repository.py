"""Repository for the append-only memory audit log.

There is deliberately no update and no delete here. The database refuses both anyway - see
`install_append_only_triggers` - and leaving the methods off the repository means the only way to
reach them is to write SQL that contradicts the table's stated purpose, which is a decision someone
has to make out loud rather than an oversight waiting to happen.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.memory_audit import MemoryAuditRecord


def snapshot_of(record: Any) -> dict[str, Any]:
    """The memory as it was, so that a row which has been deleted can still be read.

    `content` and `normalized_content` are the reason this exists: the whole question after a hard
    delete is "what was it that disappeared". Embeddings are left out - they are large, derivable, and
    tell nobody anything a human is asking about.
    """
    return {
        "memory_id": record.id,
        "category": record.category,
        "content": record.content,
        "normalized_content": record.normalized_content,
        "subject_key": record.subject_key,
        "importance": record.importance,
        "source": record.source,
        "status": record.status,
        "confidence": record.confidence,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


class MemoryAuditRepository:
    """Read and append operations for MemoryAuditRecord. Nothing else."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def record(
        self,
        *,
        action: str,
        memory_id: str,
        actor: str,
        source: str,
        snapshot_json: dict[str, Any] | None = None,
    ) -> MemoryAuditRecord:
        """Append one entry. This is the only way to write to the table."""
        entry = MemoryAuditRecord(
            action=action,
            memory_id=memory_id,
            actor=actor,
            source=source,
            snapshot_json=snapshot_json or {},
        )
        self.db.add(entry)
        await self.db.flush()
        await self.db.refresh(entry)
        return entry

    async def list_entries(
        self,
        memory_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MemoryAuditRecord]:
        """The log, newest first, optionally narrowed to one memory or one kind of operation."""
        stmt = select(MemoryAuditRecord)
        if memory_id:
            stmt = stmt.where(MemoryAuditRecord.memory_id == memory_id)
        if action:
            stmt = stmt.where(MemoryAuditRecord.action == action.upper().strip())
        stmt = stmt.order_by(MemoryAuditRecord.created_at.desc()).limit(limit).offset(offset)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def count_entries(self) -> int:
        """How much has been recorded in total."""
        result = await self.db.execute(select(func.count()).select_from(MemoryAuditRecord))
        return int(result.scalar_one())

    async def get_for_memory(self, memory_id: str) -> list[MemoryAuditRecord]:
        """Everything that has happened to one memory, oldest first - the readable history of it."""
        stmt = (
            select(MemoryAuditRecord)
            .where(MemoryAuditRecord.memory_id == memory_id)
            .order_by(MemoryAuditRecord.created_at.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def purge_requested_by(self) -> None:  # pragma: no cover - documentation of intent
        """Not implemented, and not to be.

        The triggers on this table block DELETE and UPDATE. Removing a memory's history is an operator
        decision that belongs outside the application: drop the triggers, then delete.
        """
        raise NotImplementedError(
            "The memory audit log is append-only by design; its rows are removed by an operator, "
            "not by this application."
        )
