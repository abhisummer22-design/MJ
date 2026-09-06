"""Repository for managing MemoryRecord persistence in SQLite."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.memory import MemoryRecord, utc_now


class MemoryRepository:
    """Repository operations for MemoryRecord entities in SQLite."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        category: str,
        content: str,
        normalized_content: str,
        importance: float = 0.5,
        source: str = "USER_EXPLICIT",
        status: str = "ACTIVE",
        confidence: float = 1.0,
        subject_key: str | None = None,
        expires_at: datetime | None = None,
        metadata_json: dict[str, Any] | None = None,
        embedding: list[float] | None = None,
        id: str | None = None,
    ) -> MemoryRecord:
        """Create and persist a new MemoryRecord."""
        record = MemoryRecord(
            category=category.upper().strip(),
            content=content.strip(),
            normalized_content=normalized_content.strip(),
            importance=max(0.0, min(1.0, importance)),
            source=source.upper().strip(),
            status=status.upper().strip(),
            confidence=max(0.0, min(1.0, confidence)),
            subject_key=subject_key.strip() if subject_key else None,
            expires_at=expires_at,
            metadata_json=metadata_json or {},
            embedding=embedding,
        )
        if id:
            record.id = id

        self.db.add(record)
        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def get(self, id: str) -> MemoryRecord | None:
        """Retrieve a MemoryRecord by primary key ID."""
        stmt = select(MemoryRecord).where(MemoryRecord.id == id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list(
        self,
        category: str | None = None,
        status: str = "ACTIVE",
        limit: int = 50,
        offset: int = 0,
    ) -> list[MemoryRecord]:
        """List memory records filtered by optional category and status."""
        stmt = select(MemoryRecord).where(MemoryRecord.status == status)
        if category:
            stmt = stmt.where(MemoryRecord.category == category.upper())
        stmt = stmt.order_by(MemoryRecord.importance.desc(), MemoryRecord.updated_at.desc()).limit(limit).offset(offset)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def find_by_normalized_content(
        self,
        normalized_content: str,
        category: str | None = None,
        status: str = "ACTIVE",
    ) -> MemoryRecord | None:
        """Find an existing memory matching exact normalized content for deduplication."""
        stmt = select(MemoryRecord).where(
            MemoryRecord.normalized_content == normalized_content.strip(),
            MemoryRecord.status == status,
        )
        if category:
            stmt = stmt.where(MemoryRecord.category == category.upper())
        stmt = stmt.limit(1)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def find_conflicts(
        self,
        subject_key: str,
        category: str | None = None,
        status: str = "ACTIVE",
    ) -> list[MemoryRecord]:
        """Find active memories sharing the same subject_key (e.g. 'preferred_browser')."""
        if not subject_key:
            return []
        stmt = select(MemoryRecord).where(
            MemoryRecord.subject_key == subject_key.strip(),
            MemoryRecord.status == status,
        )
        if category:
            stmt = stmt.where(MemoryRecord.category == category.upper())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def search(
        self,
        query: str,
        category: str | None = None,
        status: str = "ACTIVE",
        limit: int = 50,
    ) -> list[MemoryRecord]:
        """Search active memories by lexical token matching across content and normalized_content."""
        tokens = [t.lower().strip() for t in re.findall(r"\b\w{2,}\b", query) if len(t.strip()) >= 2]
        stmt = select(MemoryRecord).where(MemoryRecord.status == status)
        if category:
            stmt = stmt.where(MemoryRecord.category == category.upper())

        if tokens:
            conditions = []
            for token in tokens:
                conditions.append(MemoryRecord.content.ilike(f"%{token}%"))
                conditions.append(MemoryRecord.normalized_content.ilike(f"%{token}%"))
            stmt = stmt.where(or_(*conditions))

        stmt = stmt.order_by(MemoryRecord.importance.desc(), MemoryRecord.updated_at.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def update(
        self,
        id: str,
        content: str | None = None,
        normalized_content: str | None = None,
        importance: float | None = None,
        status: str | None = None,
        confidence: float | None = None,
        subject_key: str | None = None,
        metadata_json: dict[str, Any] | None = None,
        expires_at: datetime | None = None,
        embedding: list[float] | None = None,
    ) -> MemoryRecord | None:
        """Update existing MemoryRecord fields."""
        record = await self.get(id)
        if not record:
            return None

        if content is not None:
            record.content = content.strip()
            record.embedding = embedding
        if normalized_content is not None:
            record.normalized_content = normalized_content.strip()
        if importance is not None:
            record.importance = max(0.0, min(1.0, importance))
        if status is not None:
            record.status = status.upper().strip()
        if confidence is not None:
            record.confidence = max(0.0, min(1.0, confidence))
        if subject_key is not None:
            record.subject_key = subject_key.strip()
        if metadata_json is not None:
            record.metadata_json = metadata_json
        if expires_at is not None:
            record.expires_at = expires_at

        record.updated_at = utc_now()
        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def supersede(self, id: str) -> bool:
        """Mark memory as SUPERSEDED."""
        record = await self.get(id)
        if not record:
            return False
        record.status = "SUPERSEDED"
        record.updated_at = utc_now()
        await self.db.flush()
        return True

    async def delete(self, id: str) -> bool:
        """Hard delete a memory by ID."""
        stmt = delete(MemoryRecord).where(MemoryRecord.id == id)
        result = await self.db.execute(stmt)
        return (result.rowcount or 0) > 0

    async def cleanup_expired(self, now: datetime | None = None) -> int:
        """Mark all expired active memories as EXPIRED."""
        cutoff = now or datetime.now(UTC)
        stmt = select(MemoryRecord).where(
            MemoryRecord.status == "ACTIVE",
            MemoryRecord.expires_at.is_not(None),
            MemoryRecord.expires_at <= cutoff,
        )
        result = await self.db.execute(stmt)
        expired_records = list(result.scalars().all())
        for rec in expired_records:
            rec.status = "EXPIRED"
            rec.updated_at = utc_now()
        await self.db.flush()
        return len(expired_records)
