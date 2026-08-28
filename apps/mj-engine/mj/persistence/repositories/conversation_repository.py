"""Repository for managing Conversation persistence records."""

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.conversation import Conversation, utc_now


class ConversationRepository:
    """Repository operations for Conversation entities."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        session_id: str,
        id: str | None = None,
        title: str = "New Conversation",
        metadata_json: dict[str, Any] | None = None,
    ) -> Conversation:
        """Create and persist a new Conversation."""
        conv = Conversation(
            session_id=session_id,
            title=title,
            metadata_json=metadata_json or {},
        )
        if id:
            conv.id = id

        self.db.add(conv)
        await self.db.flush()
        await self.db.refresh(conv)
        return conv

    async def get(self, id: str) -> Conversation | None:
        """Retrieve a Conversation by primary key ID."""
        stmt = select(Conversation).where(Conversation.id == id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_session(self, session_id: str, limit: int = 50, offset: int = 0) -> list[Conversation]:
        """List conversations for a specific session ordered by created_at descending."""
        stmt = (
            select(Conversation)
            .where(Conversation.session_id == session_id)
            .order_by(Conversation.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def update(
        self,
        id: str,
        title: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Conversation | None:
        """Update an existing Conversation."""
        conv = await self.get(id)
        if not conv:
            return None

        if title is not None:
            conv.title = title
        if metadata_json is not None:
            conv.metadata_json = metadata_json
        conv.updated_at = utc_now()

        await self.db.flush()
        await self.db.refresh(conv)
        return conv

    async def delete(self, id: str) -> bool:
        """Delete a Conversation by ID."""
        stmt = delete(Conversation).where(Conversation.id == id)
        result = await self.db.execute(stmt)
        return (result.rowcount or 0) > 0
