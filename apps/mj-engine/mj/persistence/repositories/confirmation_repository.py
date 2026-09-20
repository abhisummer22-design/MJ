"""Async repository for persisting and querying ConfirmationRecord models."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.confirmation import ConfirmationRecord


class ConfirmationRepository:
    """Provides strongly typed CRUD and query operations for ConfirmationRecord entities."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        tool_name: str,
        risk_level: str,
        title: str,
        description: str,
        target: str,
        arguments_summary_json: dict[str, Any],
        task_id: str | None = None,
        step_id: str | None = None,
        status: str = "PENDING",
        expires_at: datetime | None = None,
        metadata_json: dict[str, Any] | None = None,
        confirmation_id: str | None = None,
    ) -> ConfirmationRecord:
        """Insert and commit a new confirmation record."""
        record = ConfirmationRecord(
            tool_name=tool_name,
            risk_level=risk_level,
            title=title,
            description=description,
            target=target,
            arguments_summary_json=arguments_summary_json,
            task_id=task_id,
            step_id=step_id,
            status=status,
            expires_at=expires_at,
            metadata_json=metadata_json or {},
        )
        if confirmation_id:
            record.confirmation_id = confirmation_id

        self.db.add(record)
        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def get_by_id(self, confirmation_id: str) -> ConfirmationRecord | None:
        """Retrieve confirmation record by its primary ID."""
        result = await self.db.execute(
            select(ConfirmationRecord).where(ConfirmationRecord.confirmation_id == confirmation_id)
        )
        return result.scalar_one_or_none()

    async def get_pending_by_task(self, task_id: str) -> Sequence[ConfirmationRecord]:
        """Fetch all PENDING confirmation records for a specific task."""
        result = await self.db.execute(
            select(ConfirmationRecord)
            .where(
                ConfirmationRecord.task_id == task_id,
                ConfirmationRecord.status == "PENDING",
            )
            .order_by(ConfirmationRecord.created_at.desc())
        )
        return result.scalars().all()

    async def list_pending(self, limit: int = 50) -> Sequence[ConfirmationRecord]:
        """List active pending confirmations."""
        result = await self.db.execute(
            select(ConfirmationRecord)
            .where(ConfirmationRecord.status == "PENDING")
            .order_by(ConfirmationRecord.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    async def list_pending_with_expiry(self, limit: int = 1000) -> Sequence[ConfirmationRecord]:
        """PENDING confirmations that have an expiry, oldest first. Whether one is overdue is decided by the caller."""
        result = await self.db.execute(
            select(ConfirmationRecord)
            .where(ConfirmationRecord.status == "PENDING", ConfirmationRecord.expires_at.is_not(None))
            .order_by(ConfirmationRecord.created_at.asc())
            .limit(limit)
        )
        return result.scalars().all()

    async def mark_expired_if_pending(
        self, confirmation_id: str, now: datetime | None = None
    ) -> ConfirmationRecord | None:
        """EXPIRED, but only if it is still PENDING, so an answer that landed a moment ago is never overwritten.

        Returns the updated record, or None if it was no longer pending (or does not exist).
        """
        moment = now or datetime.now(UTC)
        result = await self.db.execute(
            update(ConfirmationRecord)
            .where(ConfirmationRecord.confirmation_id == confirmation_id, ConfirmationRecord.status == "PENDING")
            .values(status="EXPIRED", resolved_by="system_expiry", resolved_at=moment, updated_at=moment)
        )
        if not result.rowcount:
            return None
        await self.db.flush()
        record = await self.get_by_id(confirmation_id)
        if record is not None:
            await self.db.refresh(record)
        return record

    async def update_status(
        self,
        confirmation_id: str,
        status: str,
        resolved_by: str | None = None,
        resolved_at: datetime | None = None,
    ) -> ConfirmationRecord | None:
        """Update confirmation status and resolution metadata."""
        record = await self.get_by_id(confirmation_id)
        if record is None:
            return None

        now = resolved_at or datetime.now(UTC)
        record.status = status
        record.resolved_by = resolved_by
        record.resolved_at = now
        record.updated_at = now
        await self.db.flush()
        await self.db.refresh(record)
        return record
