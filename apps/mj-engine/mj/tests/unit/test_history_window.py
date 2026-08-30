"""Regression tests for MJ-BUG-003.

A bounded context window must carry the *newest* turns. Taking the first N rows instead
froze the window on the opening of the conversation, so once a conversation passed the
limit the message the user had just sent never reached the model and MJ kept answering an
old turn.
"""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from mj.ai.base import AIRequest, AIResponse
from mj.core.config import Settings
from mj.main import create_app
from mj.persistence.database import DatabaseManager
from mj.persistence.service import PersistenceService


def make_settings(**overrides: object) -> Settings:
    """Build isolated test settings for an engine instance."""
    base = {
        "APP_NAME": "MJ-History-Test",
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "AI_BASE_URL": "http://ai.local/v1",
        "AI_MODEL": "qwen3:14b",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide an isolated in-memory database session."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    async with manager.session() as session:
        yield session
    await manager.close()


# ==========================================
# Repository / service windowing
# ==========================================


@pytest.mark.asyncio
async def test_recent_history_returns_newest_turns_in_chronological_order(
    db_session: AsyncSession,
) -> None:
    """The window keeps the latest messages, ordered oldest to newest."""
    service = PersistenceService(db_session)
    conv = await service.resolve_active_conversation(session_id="window-1")

    for i in range(1, 13):
        await service.append_message(conversation_id=conv.id, role="user", content=f"msg-{i:02d}")

    recent = await service.get_recent_conversation_history(conversation_id=conv.id, limit=5)

    assert [m.content for m in recent] == ["msg-08", "msg-09", "msg-10", "msg-11", "msg-12"]


@pytest.mark.asyncio
async def test_recent_history_always_ends_with_the_latest_message(
    db_session: AsyncSession,
) -> None:
    """The message just appended is always the last item in the window."""
    service = PersistenceService(db_session)
    conv = await service.resolve_active_conversation(session_id="window-2")

    for i in range(1, 31):
        await service.append_message(conversation_id=conv.id, role="user", content=f"msg-{i:02d}")
    await service.append_message(conversation_id=conv.id, role="user", content="mera naam kya hai")

    recent = await service.get_recent_conversation_history(conversation_id=conv.id, limit=10)

    assert len(recent) == 10
    assert recent[-1].content == "mera naam kya hai"


@pytest.mark.asyncio
async def test_recent_history_returns_everything_below_the_limit(
    db_session: AsyncSession,
) -> None:
    """A short conversation is returned whole, still in chronological order."""
    service = PersistenceService(db_session)
    conv = await service.resolve_active_conversation(session_id="window-3")

    for content in ["hello", "hi there", "kaise ho"]:
        await service.append_message(conversation_id=conv.id, role="user", content=content)

    recent = await service.get_recent_conversation_history(conversation_id=conv.id, limit=20)

    assert [m.content for m in recent] == ["hello", "hi there", "kaise ho"]


@pytest.mark.asyncio
async def test_full_history_query_still_returns_oldest_first(db_session: AsyncSession) -> None:
    """The unbounded history query used by /sessions keeps its original semantics."""
    service = PersistenceService(db_session)
    conv = await service.resolve_active_conversation(session_id="window-4")

    for i in range(1, 6):
        await service.append_message(conversation_id=conv.id, role="user", content=f"msg-{i}")

    history = await service.get_conversation_history(conversation_id=conv.id)

    assert [m.content for m in history] == ["msg-1", "msg-2", "msg-3", "msg-4", "msg-5"]


# ==========================================
# Route behavior past the window limit
# ==========================================


def test_chat_sends_the_latest_message_after_the_window_fills() -> None:
    """Past the limit, /chat still puts the newest user turn last in the request."""
    app = create_app(settings=make_settings(AI_HISTORY_LIMIT=6))

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_generate:
        mock_generate.return_value = AIResponse(content="ok", model="qwen3:14b", finish_reason="stop")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            for i in range(1, 7):
                client.post("/chat", json={"text": f"filler {i}", "session_id": "roll-1"})
            client.post("/chat", json={"text": "mera naam kya hai", "session_id": "roll-1"})

        sent: AIRequest = mock_generate.call_args.args[0]

    turns = [m for m in sent.messages if m.role != "system"]
    assert len(turns) == 6, "window must stay bounded"
    assert turns[-1].role == "user"
    assert turns[-1].content == "mera naam kya hai"
    assert not any(m.content == "filler 1" for m in turns), "oldest turns must roll off"


def test_ws_sends_the_latest_message_after_the_window_fills() -> None:
    """Past the limit, /ws still puts the newest user turn last in the request."""
    app = create_app(settings=make_settings(AI_HISTORY_LIMIT=6))
    captured: list[AIRequest] = []

    async def capture_stream(request: AIRequest, **kwargs: object) -> AsyncIterator[str]:
        captured.append(request)
        yield "ok"

    token = app.state.token_manager.token
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=capture_stream),
        TestClient(app, headers={"X-MJ-Token": token}) as client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        for i in range(1, 8):
            text = "mera naam kya hai" if i == 7 else f"filler {i}"
            ws.send_json(
                {
                    "type": "USER_INPUT",
                    "request_id": f"req-{i}",
                    "session_id": "roll-2",
                    "text": text,
                }
            )
            while ws.receive_json()["type"] != "RESPONSE_COMPLETE":
                pass

    turns = [m for m in captured[-1].messages if m.role != "system"]
    assert len(turns) == 6
    assert turns[-1].content == "mera naam kya hai"
    assert not any(m.content == "filler 1" for m in turns)


def test_ws_strips_leading_blank_lines_from_the_reply() -> None:
    """A reply that opens with blank lines is not rendered with an empty gap."""
    app = create_app(settings=make_settings())

    async def padded_stream(request: AIRequest, **kwargs: object) -> AsyncIterator[str]:
        yield "\n\n"
        yield "Main MJ hoon."

    token = app.state.token_manager.token
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=padded_stream),
        TestClient(app, headers={"X-MJ-Token": token}) as client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        ws.send_json({"type": "USER_INPUT", "request_id": "req-pad", "session_id": "pad-1", "text": "hi"})

        deltas: list[str] = []
        while True:
            msg = ws.receive_json()
            if msg["type"] == "TEXT_DELTA":
                deltas.append(msg["content"])
            elif msg["type"] == "RESPONSE_COMPLETE":
                break

    assert "".join(deltas) == "Main MJ hoon."
