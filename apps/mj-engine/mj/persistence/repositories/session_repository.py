"""Repository for managing Session persistence records."""

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.session import Session, utc_now


class SessionRepository:
    """Repository operations for Session entities."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        id: str | None = None,
        status: str = "ACTIVE",
        metadata_json: dict[str, Any] | None = None,
    ) -> Session:
        """Create and persist a new Session."""
        session = Session(
            status=status,
            metadata_json=metadata_json or {},
        )
        if id:
            session.id = id

        self.db.add(session)
        await self.db.flush()
        await self.db.refresh(session)
        return session

    async def get(self, id: str) -> Session | None:
        """Retrieve a Session by primary key ID."""
        stmt = select(Session).where(Session.id == id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list(self, limit: int = 50, offset: int = 0) -> list[Session]:
        """List sessions ordered by created_at descending."""
        stmt = select(Session).order_by(Session.created_at.desc()).limit(limit).offset(offset)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def update(
        self,
        id: str,
        status: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Session | None:
        """Update an existing Session."""
        session = await self.get(id)
        if not session:
            return None

        if status is not None:
            session.status = status
        if metadata_json is not None:
            session.metadata_json = metadata_json
        session.updated_at = utc_now()

        await self.db.flush()
        await self.db.refresh(session)
        return session

    async def delete(self, id: str) -> bool:
        """Delete a Session by ID."""
        stmt = delete(Session).where(Session.id == id)
        result = await self.db.execute(stmt)
        return (result.rowcount or 0) > 0
