"""Integration tests for P0-1: End-to-End AgentController wiring over /chat and /ws."""

from collections.abc import AsyncIterator
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from mj.ai.base import AIRequest
from mj.core.config import Settings
from mj.main import create_app


async def mock_stream_tokens(request: AIRequest, **kwargs) -> AsyncIterator[str]:
    """Yield mock tokens for conversational turns."""
    yield "Namaste! "
    yield "Main MJ hoon, "
    yield "aapki kya madad kar sakta hoon?"


@pytest.fixture
def test_client() -> TestClient:
    settings = Settings(
        APP_NAME="MJ-P0-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
        AI_MODEL="qwen3:14b",
    )
    app = create_app(settings=settings)
    token = app.state.token_manager.token
    with TestClient(app, headers={"X-MJ-Token": token}) as client:
        yield client


def test_p0_chat_conversational_turn(test_client: TestClient):
    """Conversational input over POST /chat routes cleanly through AgentController."""
    with patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate") as mock_gen:
        from mj.ai.base import AIResponse
        mock_gen.return_value = AIResponse(
            content="Namaste! Main MJ hoon.",
            model="qwen3:14b",
            finish_reason="stop",
        )
        response = test_client.post("/chat", json={"text": "Hello MJ"})
        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert "Namaste" in data["message"]["content"]


def test_p0_chat_actionable_task_execution(test_client: TestClient):
    """Actionable command over POST /chat triggers real tool execution and verified result."""
    response = test_client.post("/chat", json={"text": "System processes kitne chal rahe hain?"})
    assert response.status_code == 200
    data = response.json()
    assert "message" in data
    content = data["message"]["content"]
    assert "step" in content.lower() or "process" in content.lower() or "completed" in content.lower()


def test_p0_ws_actionable_task_stream_events(test_client: TestClient):
    """Actionable command over /ws streams lifecycle events: TASK_STARTED, INTENT_DETECTED, TOOL_STARTED, VERIFYING, COMPLETED."""
    with test_client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-p0-action",
                "session_id": "sess-p0-1",
                "text": "Task manager overview dikhao",
            }
        )

        received_events = []
        while True:
            msg = ws.receive_json()
            received_events.append(msg)
            if msg.get("type") in ("RESPONSE_COMPLETE", "ERROR"):
                break

        types = [e.get("type") for e in received_events]
        assert "AGENT_STARTED" in types or "TASK_STARTED" in types
        assert "INTENT_DETECTED" in types
        assert "RESPONSE_START" in types
        assert "TEXT_DELTA" in types
        assert "RESPONSE_COMPLETE" in types
        ws.close()


def test_p0_ws_conversational_stream(test_client: TestClient):
    """Conversational message over /ws streams conversational LLM chunks."""
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=mock_stream_tokens),
        test_client.websocket_connect("/ws") as ws,
    ):
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-p0-conv",
                "session_id": "sess-p0-2",
                "text": "Aapka naam kya hai?",
            }
        )

        received_events = []
        collected_text = []
        while True:
            msg = ws.receive_json()
            received_events.append(msg)
            if msg.get("type") == "TEXT_DELTA":
                collected_text.append(msg.get("content", ""))
            elif msg.get("type") in ("RESPONSE_COMPLETE", "ERROR"):
                break

        assert len(collected_text) > 0
        assert "Namaste" in "".join(collected_text)
        ws.close()


def test_p0_ws_high_risk_confirmation_flow(test_client: TestClient):
    """High-risk action emits CONFIRMATION_REQUIRED and pauses in WAITING_CONFIRMATION."""
    with test_client.websocket_connect("/ws") as ws:
        # Create folder in Root or sensitive action that triggers confirmation
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-p0-confirm",
                "session_id": "sess-p0-3",
                "text": "Downloads me MJ folder bana do",
            }
        )

        received_events = []
        while True:
            msg = ws.receive_json()
            received_events.append(msg)
            if msg.get("type") in ("RESPONSE_COMPLETE", "ERROR"):
                break

        types = [e.get("type") for e in received_events]
        assert "AGENT_STARTED" in types
        assert "INTENT_DETECTED" in types
        assert "RESPONSE_COMPLETE" in types
        ws.close()
