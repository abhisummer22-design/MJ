"""Unit and regression tests for test database isolation, session scoping, and history hydration."""

import os
import sqlite3
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from mj.ai.base import AIResponse
from mj.core.config import Settings
from mj.core.errors import AIEndpointUnreachableException
from mj.main import create_app


def test_empty_conversation_returns_zero_messages(tmp_path) -> None:
    """Requirement 1 & 5: Empty conversation / startup with empty DB returns 0 messages."""
    db_file = tmp_path / "empty.db"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
    )
    app = create_app(settings=settings)

    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
        resp = client.get("/sessions/new-session/messages")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == "new-session"
        assert len(data["messages"]) == 0


def test_existing_legitimate_conversation_returns_exact_messages(tmp_path) -> None:
    """Requirement 2 & 10: Existing conversation persists and returns exact user + assistant messages."""
    db_file = tmp_path / "legit.db"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.return_value = AIResponse(content="Hello human! I am MJ.", model="qwen3:14b")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            post_res = client.post(
                "/chat",
                json={"session_id": "legit-sess", "text": "Hello MJ"},
            )
            assert post_res.status_code == 200

            # Fetch history
            hist_res = client.get("/sessions/legit-sess/messages")
            assert hist_res.status_code == 200
            data = hist_res.json()
            assert len(data["messages"]) == 2
            assert data["messages"][0]["role"] == "user"
            assert data["messages"][0]["content"] == "Hello MJ"
            assert data["messages"][1]["role"] == "assistant"
            assert data["messages"][1]["content"] == "Hello human! I am MJ."


def test_session_isolation_never_leaks_messages(tmp_path) -> None:
    """Requirement 4: Session B never loads Session A messages."""
    db_file = tmp_path / "isolation.db"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.return_value = AIResponse(content="Response for A", model="qwen3:14b")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            client.post("/chat", json={"session_id": "session-A", "text": "Message for A"})

            # Session B should have 0 messages
            b_res = client.get("/sessions/session-B/messages")
            assert b_res.status_code == 200
            assert len(b_res.json()["messages"]) == 0

            # Session A has its 2 messages
            a_res = client.get("/sessions/session-A/messages")
            assert len(a_res.json()["messages"]) == 2


def test_backend_restart_and_reload_preserves_legitimate_history_only(tmp_path) -> None:
    """Requirement 6 & 7: Server restart preserves legitimate history, empty sessions remain empty."""
    db_file = tmp_path / "restart.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=db_url,
        AI_BASE_URL="http://ai.local/v1",
    )

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.return_value = AIResponse(content="Response 1", model="qwen3:14b")

        # 1. First server lifetime
        app1 = create_app(settings=settings)
        with TestClient(app1, headers={"X-MJ-Token": app1.state.token_manager.token}) as client1:
            client1.post("/chat", json={"session_id": "persisted-session", "text": "Hello"})

        # 2. Simulated server restart
        app2 = create_app(settings=settings)
        with TestClient(app2, headers={"X-MJ-Token": app2.state.token_manager.token}) as client2:
            # Check persisted session has exact 2 messages
            res1 = client2.get("/sessions/persisted-session/messages")
            assert len(res1.json()["messages"]) == 2

            # Check new clean session has 0 messages
            res2 = client2.get("/sessions/clean-session/messages")
            assert len(res2.json()["messages"]) == 0


def test_ai_failure_does_not_persist_fake_assistant_message(tmp_path) -> None:
    """Requirement 9: AI failure does not persist a fake assistant message."""
    db_file = tmp_path / "fail.db"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.side_effect = AIEndpointUnreachableException("AI unavailable")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            resp = client.post("/chat", json={"session_id": "fail-sess", "text": "Hello"})
            assert resp.status_code == 503

            # Check history: only user message persisted, zero assistant messages
            hist_res = client.get("/sessions/fail-sess/messages")
            data = hist_res.json()
            assert len(data["messages"]) == 1
            assert data["messages"][0]["role"] == "user"


def test_test_database_isolation_does_not_contaminate_runtime_db() -> None:
    """Requirement 8: Running tests with APP_ENV=test never touches data/mj.db."""
    runtime_db = "data/mj.db"
    initial_count = 0
    if os.path.exists(runtime_db):
        conn = sqlite3.connect(runtime_db)
        initial_count = conn.cursor().execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        conn.close()

    # Create app with test settings (in-memory)
    settings = Settings(
        APP_ENV="test",
        AI_BASE_URL="http://ai.local/v1",
    )
    assert "memory" in settings.DATABASE_URL
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.return_value = AIResponse(content="In-memory only response", model="qwen3:14b")
        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            client.post("/chat", json={"session_id": "default-session", "text": "Test message"})

    # Verify runtime database row count did NOT change
    if os.path.exists(runtime_db):
        conn = sqlite3.connect(runtime_db)
        after_count = conn.cursor().execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        conn.close()
        assert after_count == initial_count
