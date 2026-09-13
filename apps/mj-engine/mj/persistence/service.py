"""Persistence service coordinating repositories for sessions, conversations, and messages."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.session_logger import log_session_activity
from mj.persistence.models.conversation import Conversation
from mj.persistence.models.message import Message
from mj.persistence.models.session import Session
from mj.persistence.repositories.confirmation_repository import ConfirmationRepository
from mj.persistence.repositories.conversation_repository import ConversationRepository
from mj.persistence.repositories.memory_repository import MemoryRepository
from mj.persistence.repositories.message_repository import MessageRepository
from mj.persistence.repositories.session_repository import SessionRepository


class PersistenceService:
    """High-level persistence service providing transactional entity coordination."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.conversations = ConversationRepository(db)
        self.messages = MessageRepository(db)
        self.memories = MemoryRepository(db)
        self.confirmations = ConfirmationRepository(db)

    async def create_session(
        self,
        id: str | None = None,
        status: str = "ACTIVE",
        metadata_json: dict[str, Any] | None = None,
    ) -> Session:
        """Create a new session."""
        session = await self.sessions.create(id=id, status=status, metadata_json=metadata_json)
        log_session_activity(session_id=session.id, event="SESSION_CREATED", details=f"status={status}")
        return session

    async def get_or_create_session(
        self,
        session_id: str,
        status: str = "ACTIVE",
        metadata_json: dict[str, Any] | None = None,
    ) -> Session:
        """Retrieve existing session or create it if not found."""
        session = await self.sessions.get(session_id)
        if session:
            log_session_activity(session_id=session.id, event="SESSION_ACCESSED", details=f"status={session.status}")
            return session
        created = await self.sessions.create(id=session_id, status=status, metadata_json=metadata_json)
        log_session_activity(session_id=created.id, event="SESSION_CREATED", details=f"status={status}")
        return created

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

    async def resolve_active_conversation(
        self,
        session_id: str,
        default_title: str = "Active Conversation",
    ) -> Conversation:
        """Resolve or create an active conversation under the given session without duplicating."""
        await self.get_or_create_session(session_id)
        existing_convs = await self.conversations.list_by_session(session_id, limit=1)
        if existing_convs:
            return existing_convs[0]
        return await self.conversations.create(
            session_id=session_id,
            title=default_title,
        )

    async def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        id: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Message:
        """Append a message to a conversation."""
        # Check idempotency if explicit ID is provided
        if id:
            existing = await self.messages.get(id)
            if existing:
                return existing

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

    async def get_recent_conversation_history(
        self,
        conversation_id: str,
        limit: int = 20,
    ) -> list[Message]:
        """Fetch the most recent messages of a conversation, oldest to newest.

        A bounded context window has to keep the *latest* turns. Taking the first N rows
        in ascending order instead freezes the window on the opening of the conversation,
        so the message the user just sent never reaches the model.

        Args:
            conversation_id: Conversation to read.
            limit: Maximum number of most-recent messages to return.

        Returns:
            Up to ``limit`` messages in chronological order, ending with the newest.
        """
        newest_first = await self.messages.list_by_conversation(
            conversation_id=conversation_id,
            limit=limit,
            ascending=False,
        )
        return list(reversed(newest_first))

    async def get_session_messages(
        self,
        session_id: str,
        limit: int = 100,
        ascending: bool = True,
    ) -> tuple[Conversation | None, list[Message]]:
        """Fetch active conversation and its chronological message history for a session."""
        existing_convs = await self.conversations.list_by_session(session_id, limit=1)
        if not existing_convs:
            return None, []
        active_conv = existing_convs[0]
        messages = await self.messages.list_by_conversation(
            conversation_id=active_conv.id,
            limit=limit,
            ascending=ascending,
        )
        return active_conv, messages

    async def clear_session_messages(self, session_id: str) -> int:
        """Delete all messages across conversations for a session."""
        convs = await self.conversations.list_by_session(session_id, limit=100)
        total_deleted = 0
        for conv in convs:
            deleted = await self.messages.delete_by_conversation(conv.id)
            total_deleted += deleted
        return total_deleted

