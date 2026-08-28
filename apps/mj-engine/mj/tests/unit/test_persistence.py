"""Unit tests for SQLite + SQLAlchemy persistence foundation."""

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.errors import InvalidRequestException
from mj.persistence.database import DatabaseManager
from mj.persistence.repositories.conversation_repository import ConversationRepository
from mj.persistence.repositories.message_repository import MessageRepository
from mj.persistence.repositories.session_repository import SessionRepository
from mj.persistence.service import PersistenceService


@pytest_asyncio.fixture
async def test_db_manager():
    """Create an isolated in-memory SQLite database manager for each test."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    yield manager
    await manager.close()


@pytest_asyncio.fixture
async def db_session(test_db_manager) -> AsyncSession:
    """Yield an isolated session within the test in-memory database."""
    async with test_db_manager.session() as session:
        yield session


# ==========================================
# 1. Database Connection & Manager Tests
# ==========================================


@pytest.mark.asyncio
async def test_database_manager_init_and_close(test_db_manager: DatabaseManager):
    """DatabaseManager initializes schema tables and closes without error."""
    assert test_db_manager.engine is not None
    assert test_db_manager.session_factory is not None


# ==========================================
# 2. Session Repository Tests
# ==========================================


@pytest.mark.asyncio
async def test_session_lifecycle(db_session: AsyncSession):
    """Create, retrieve, update, and list Sessions."""
    repo = SessionRepository(db_session)

    # Create
    sess = await repo.create(id="sess-001", status="ACTIVE", metadata_json={"env": "test"})
    assert sess.id == "sess-001"
    assert sess.status == "ACTIVE"
    assert sess.metadata_json == {"env": "test"}
    assert sess.created_at is not None

    # Get
    fetched = await repo.get("sess-001")
    assert fetched is not None
    assert fetched.id == "sess-001"

    # Update
    updated = await repo.update("sess-001", status="CLOSED", metadata_json={"env": "test", "closed": True})
    assert updated is not None
    assert updated.status == "CLOSED"
    assert updated.metadata_json["closed"] is True

    # List
    sessions = await repo.list()
    assert len(sessions) == 1
    assert sessions[0].id == "sess-001"


# ==========================================
# 3. Conversation Repository Tests
# ==========================================


@pytest.mark.asyncio
async def test_conversation_lifecycle(db_session: AsyncSession):
    """Create, retrieve, list by session, and update Conversations."""
    sess_repo = SessionRepository(db_session)
    conv_repo = ConversationRepository(db_session)

    # Create parent session
    await sess_repo.create(id="sess-conv-test")

    # Create conversations
    c1 = await conv_repo.create(session_id="sess-conv-test", id="conv-001", title="General Chat")
    c2 = await conv_repo.create(session_id="sess-conv-test", id="conv-002", title="Task Automation")

    assert c1.id == "conv-001"
    assert c2.id == "conv-002"
    assert c1.title == "General Chat"
    assert c1.session_id == "sess-conv-test"

    # List by session
    convs = await conv_repo.list_by_session("sess-conv-test")
    assert len(convs) == 2

    # Update title
    updated = await conv_repo.update("conv-001", title="Updated Chat Title")
    assert updated is not None
    assert updated.title == "Updated Chat Title"


# ==========================================
# 4. Message Repository & Chronological Tests
# ==========================================


@pytest.mark.asyncio
async def test_message_lifecycle_and_ordering(db_session: AsyncSession):
    """Messages are created, validated by role, and retrieved in chronological order."""
    sess_repo = SessionRepository(db_session)
    conv_repo = ConversationRepository(db_session)
    msg_repo = MessageRepository(db_session)

    await sess_repo.create(id="sess-msg-test")
    await conv_repo.create(session_id="sess-msg-test", id="conv-msg-test")

    # 1. Invalid role raises error
    with pytest.raises(InvalidRequestException) as exc_info:
        await msg_repo.create(conversation_id="conv-msg-test", role="alien", content="beep")
    assert "Invalid message role" in exc_info.value.message

    # 2. Append messages
    m1 = await msg_repo.create(conversation_id="conv-msg-test", role="user", content="Hello MJ", id="m-1")
    m2 = await msg_repo.create(
        conversation_id="conv-msg-test", role="assistant", content="Hello! How can I assist?", id="m-2"
    )
    m3 = await msg_repo.create(conversation_id="conv-msg-test", role="user", content="Tell me the weather", id="m-3")

    assert m1.role == "user"
    assert m2.role == "assistant"
    assert m3.role == "user"

    # 3. Retrieve chronological history (oldest -> newest)
    history = await msg_repo.list_by_conversation("conv-msg-test", ascending=True)
    assert len(history) == 3
    assert history[0].content == "Hello MJ"
    assert history[1].content == "Hello! How can I assist?"
    assert history[2].content == "Tell me the weather"


# ==========================================
# 5. Persistence Service Coordinator Tests
# ==========================================


@pytest.mark.asyncio
async def test_persistence_service_coordination(db_session: AsyncSession):
    """PersistenceService coordinates sessions, conversations, and chronological message logs."""
    service = PersistenceService(db_session)

    # 1. Get or create session
    session = await service.get_or_create_session("session-flow-01")
    assert session.id == "session-flow-01"

    # 2. Get or create conversation
    conv = await service.get_or_create_conversation("conv-flow-01", session_id="session-flow-01", title="Flow Test")
    assert conv.id == "conv-flow-01"

    # 3. Append messages
    await service.append_message("conv-flow-01", role="user", content="First user prompt")
    await service.append_message("conv-flow-01", role="assistant", content="First assistant reply")

    # 4. Fetch history
    history = await service.get_conversation_history("conv-flow-01")
    assert len(history) == 2
    assert history[0].role == "user"
    assert history[0].content == "First user prompt"
    assert history[1].role == "assistant"
    assert history[1].content == "First assistant reply"
