"""Persistence service coordinating repositories for sessions, conversations, and messages."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.conversation import Conversation
from mj.persistence.models.message import Message
from mj.persistence.models.session import Session
from mj.persistence.repositories.conversation_repository import ConversationRepository
from mj.persistence.repositories.message_repository import MessageRepository
from mj.persistence.repositories.session_repository import SessionRepository


class PersistenceService:
    """High-level persistence service providing transactional entity coordination."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.conversations = ConversationRepository(db)
        self.messages = MessageRepository(db)

    async def create_session(
        self,
        id: str | None = None,
        status: str = "ACTIVE",
        metadata_json: dict[str, Any] | None = None,
    ) -> Session:
        """Create a new session."""
        return await self.sessions.create(id=id, status=status, metadata_json=metadata_json)

    async def get_or_create_session(
        self,
        session_id: str,
        status: str = "ACTIVE",
        metadata_json: dict[str, Any] | None = None,
    ) -> Session:
        """Retrieve existing session or create it if not found."""
        session = await self.sessions.get(session_id)
        if session:
            return session
        return await self.sessions.create(id=session_id, status=status, metadata_json=metadata_json)

    async def create_conversation(
        self,
        session_id: str,
        id: str | None = None,
        title: str = "New Conversation",
        metadata_json: dict[str, Any] | None = None,
    ) -> Conversation:
        """Create a new conversation associated with a session."""
        # Ensure parent session exists
        await self.get_or_create_session(session_id)
        return await self.conversations.create(
            session_id=session_id,
            id=id,
            title=title,
            metadata_json=metadata_json,
        )

    async def get_or_create_conversation(
        self,
        conversation_id: str,
        session_id: str = "default-session",
        title: str = "Default Conversation",
    ) -> Conversation:
        """Retrieve existing conversation or create it alongside parent session."""
        conv = await self.conversations.get(conversation_id)
        if conv:
            return conv
        return await self.create_conversation(session_id=session_id, id=conversation_id, title=title)

    async def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        id: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Message:
        """Append a message to a conversation."""
        return await self.messages.create(
            conversation_id=conversation_id,
            role=role,
            content=content,
            id=id,
            metadata_json=metadata_json,
        )

    async def get_conversation_history(
        self,
        conversation_id: str,
        limit: int = 100,
        offset: int = 0,
        ascending: bool = True,
    ) -> list[Message]:
        """Fetch chronological message history for a conversation."""
        return await self.messages.list_by_conversation(
            conversation_id=conversation_id,
            limit=limit,
            offset=offset,
            ascending=ascending,
        )
