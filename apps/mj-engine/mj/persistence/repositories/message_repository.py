"""Repository for managing Message persistence records."""

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.errors import InvalidRequestException
from mj.persistence.models.message import Message

VALID_ROLES = {"user", "assistant", "system"}


class MessageRepository:
    """Repository operations for Message entities."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        conversation_id: str,
        role: str,
        content: str,
        id: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Message:
        """Create and persist a new Message."""
        clean_role = role.lower().strip()
        if clean_role not in VALID_ROLES:
            raise InvalidRequestException(
                f"Invalid message role '{role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}"
            )

        msg = Message(
            conversation_id=conversation_id,
            role=clean_role,
            content=content,
            metadata_json=metadata_json or {},
        )
        if id:
            msg.id = id

        self.db.add(msg)
        await self.db.flush()
        await self.db.refresh(msg)
        return msg

    async def get(self, id: str) -> Message | None:
        """Retrieve a Message by primary key ID."""
        stmt = select(Message).where(Message.id == id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_conversation(
        self,
        conversation_id: str,
        limit: int = 100,
        offset: int = 0,
        ascending: bool = True,
    ) -> list[Message]:
        """List messages for a conversation ordered chronologically (oldest -> newest by default)."""
        order_clause = Message.created_at.asc() if ascending else Message.created_at.desc()
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(order_clause)
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def delete(self, id: str) -> bool:
        """Delete a Message by ID."""
        stmt = delete(Message).where(Message.id == id)
        result = await self.db.execute(stmt)
        return (result.rowcount or 0) > 0

    async def delete_by_conversation(self, conversation_id: str) -> int:
        """Delete all messages belonging to a conversation."""
        stmt = delete(Message).where(Message.conversation_id == conversation_id)
        result = await self.db.execute(stmt)
        await self.db.flush()
        return result.rowcount or 0

