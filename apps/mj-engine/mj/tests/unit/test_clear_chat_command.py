"""Unit and integration regression tests for clear chat command handling."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient

from mj.ai.base import AIResponse
from mj.core.config import Settings
from mj.main import create_app
from mj.nlp.command_matcher import is_clear_chat_command
from mj.tools.system.clear_chat import ClearChatTool
from mj.tools.registry import get_default_tool_registry
from mj.voice.tool_bridge import build_function_declarations
from mj.voice.tool_executor import execute_voice_tool_call
from mj.execution.models import ExecutionContext
from mj.persistence.database import get_db_manager
from mj.persistence.service import PersistenceService


def test_clear_chat_command_variations():
    """Verify all expected clear-chat variations and case sensitivity."""
    positive_cases = [
        "clear chat",
        "clear chat history",
        "clear conversation",
        "delete chat",
        "delete chat history",
        "delete conversation",
        "clean chat",
        "reset chat",
        "clear messages",
        "Clear Chat",
        "CLEAR CHAT",
        "Clear Chat History",
        "CLEAR CONVERSATION",
        "clear chat please",
        "please clear chat",
        "/clear",
        "/clear-chat",
        "/clearchat",
        "chat clear karo",
        "chat delete karo",
        "chat ko clear kar do",
    ]
    for case in positive_cases:
        assert is_clear_chat_command(case) is True, f"Expected '{case}' to match clear-chat command"


def test_clear_chat_command_negative_cases():
    """Verify normal conversational and AI queries do NOT match clear-chat."""
    negative_cases = [
        "what is clear chat",
        "how to clear chat",
        "why did you clear chat",
        "explain clear chat command",
        "delete file report.pdf",
        "clear cache from browser",
        "tell me a joke",
        "who are you",
        "open notepad",
    ]
    for case in negative_cases:
        assert is_clear_chat_command(case) is False, f"Expected '{case}' NOT to match clear-chat command"


def test_clear_chat_tool_execution(tmp_path):
    """Test ClearChatTool executes and resets contexts."""
    db_file = tmp_path / "test_tool.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)

    with TestClient(app) as client:
        tool = ClearChatTool()
        assert tool.name == "system.clear_chat"

        # Dry run
        import asyncio
        dry_result = asyncio.run(tool.execute(
            context=ExecutionContext(request_id="req-1", session_id="test-session"),
            arguments={"session_id": "test-session"},
            dry_run=True,
        ))
        assert dry_result["dry_run"] is True

        # Real run
        result = asyncio.run(tool.execute(
            context=ExecutionContext(request_id="req-2", session_id="test-session"),
            arguments={"session_id": "test-session"},
            dry_run=False,
        ))
        assert result["status"] == "cleared"
        assert result["message"] == "Chat history cleared."


def test_sessions_delete_messages_endpoint(tmp_path):
    """Test DELETE /sessions/{session_id}/messages route."""
    db_file = tmp_path / "test_sessions.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)

    with TestClient(app) as client:
        headers = {"X-MJ-Token": app.state.token_manager.token}

        # Populate a message via /chat
        with patch("mj.api.routes.chat.get_ai_provider") as mock_get_ai:
            mock_provider = MagicMock()
            mock_provider.generate = AsyncMock(return_value=AIResponse(content="Hi there!", model="test-model"))
            mock_get_ai.return_value = mock_provider
            client.post(
                "/chat",
                json={"session_id": "sess-del-test", "text": "Hello"},
                headers=headers,
            )


        # Verify message exists
        get_res = client.get("/sessions/sess-del-test/messages", headers=headers)
        assert get_res.status_code == 200
        assert len(get_res.json()["messages"]) >= 1

        # Delete messages
        del_res = client.delete("/sessions/sess-del-test/messages", headers=headers)
        assert del_res.status_code == 200
        assert del_res.json()["status"] == "cleared"
        assert del_res.json()["deleted_count"] >= 1

        # Verify messages are now empty
        get_res2 = client.get("/sessions/sess-del-test/messages", headers=headers)
        assert get_res2.status_code == 200
        assert len(get_res2.json()["messages"]) == 0


def test_chat_route_clear_chat_does_not_call_ai(tmp_path):
    """Test POST /chat intercepts clear chat and does NOT call the AI provider."""
    db_file = tmp_path / "test_chat_intercept.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)

    with TestClient(app) as client:
        headers = {"X-MJ-Token": app.state.token_manager.token}

        with patch("mj.api.routes.chat.get_ai_provider") as mock_get_ai:
            mock_provider = MagicMock()
            mock_provider.generate = AsyncMock()
            mock_get_ai.return_value = mock_provider

            res = client.post(
                "/chat",
                json={"session_id": "test-chat-session", "text": "clear chat"},
                headers=headers,
            )
            assert res.status_code == 200
            data = res.json()
            assert data["message"]["content"] == "Chat history cleared."
            assert data["model"] == "system"

            # AI provider MUST NOT have been called!
            mock_provider.generate.assert_not_called()


def test_chat_route_normal_message_calls_ai(tmp_path):
    """Test POST /chat still routes normal queries to the AI provider."""
    db_file = tmp_path / "test_chat_normal.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)

    with TestClient(app) as client:
        headers = {"X-MJ-Token": app.state.token_manager.token}

        with patch("mj.api.routes.chat.get_ai_provider") as mock_get_ai:
            mock_provider = MagicMock()
            mock_provider.generate = AsyncMock(return_value=AIResponse(content="Hello from AI!", model="test-model"))
            mock_get_ai.return_value = mock_provider

            res = client.post(
                "/chat",
                json={"session_id": "test-chat-session", "text": "What is 2 + 2?"},
                headers=headers,
            )
            assert res.status_code == 200
            data = res.json()
            assert data["message"]["content"] == "Hello from AI!"
            mock_provider.generate.assert_called_once()


def test_voice_tool_registration():
    """system.clear_chat is registered, and voice is offered the curated text-chat catalogue.

    It is deliberately not *in* that catalogue: voice used to be offered all 51 registered tools
    where text chat is offered 21, which put this one on the channel with no transcript check and
    no argument stripping. Clearing the conversation is a thing the user says to the chat box
    (intercepted in chat.py/ws.py before the AI provider, and routed in the agent controller), not
    a tool for a voice turn to be handed. The curated set is the gate; see
    test_voice_tool_safety.py.
    """
    registry = get_default_tool_registry()
    assert registry.has("system.clear_chat")

    declarations = build_function_declarations(registry)
    decl_names = [d.name for d in declarations]
    assert "system__clear_chat" not in decl_names
    assert "system__delete_file" in decl_names  # the curated list is what is offered, not the registry


def test_voice_tool_executor_clear_chat(tmp_path):
    """Verify voice tool executor can run system.clear_chat."""
    db_file = tmp_path / "test_voice.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)

    with TestClient(app) as client:
        import asyncio
        result = asyncio.run(execute_voice_tool_call(
            gemini_tool_name="system__clear_chat",
            arguments={"session_id": "voice-test-session"},
            session_id="voice-test-session",
            request_id="voice-req-1",
        ))
        assert result.status.value == "COMPLETED"
        assert result.verified is True


def test_ws_clear_chat_does_not_call_ai(tmp_path):
    """Test /ws streaming route intercepts clear chat without calling AI provider."""
    db_file = tmp_path / "test_ws_clear.db"
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}", APP_ENV="test")
    app = create_app(settings)
    token = app.state.token_manager.token

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream") as mock_stream,
        TestClient(app, headers={"X-MJ-Token": token}) as client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        mock_stream.side_effect = Exception("AI stream should NOT be called for clear chat!")

        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "ws-req-clear-1",
                "session_id": "ws-clear-session",
                "input_type": "text",
                "text": "clear chat",
            }
        )

        collected_chunks = []
        while True:
            msg = ws.receive_json()
            if msg.get("type") == "TEXT_DELTA":
                collected_chunks.append(msg.get("content", ""))
            elif msg.get("type") == "RESPONSE_COMPLETE":
                break
            elif msg.get("type") == "ERROR":
                pytest.fail(f"Received unexpected error: {msg}")

        assert "".join(collected_chunks) == "Chat history cleared."
        mock_stream.assert_not_called()


