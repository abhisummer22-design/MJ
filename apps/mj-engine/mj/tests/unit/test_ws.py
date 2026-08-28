"""Unit tests for WebSocket /ws streaming endpoint with database isolation."""

from collections.abc import AsyncIterator
from unittest.mock import patch

from fastapi.testclient import TestClient

from mj.ai.base import AIRequest
from mj.core.config import Settings
from mj.core.errors import AIEndpointUnreachableException
from mj.main import create_app


async def mock_stream_tokens(request: AIRequest, **kwargs) -> AsyncIterator[str]:
    """Yield mock tokens for streaming test."""
    yield "Hello"
    yield " "
    yield "from"
    yield " "
    yield "MJ!"


def test_websocket_valid_user_input_stream() -> None:
    """Validate full WebSocket stream lifecycle: RESPONSE_START -> TEXT_DELTA -> RESPONSE_COMPLETE."""
    settings = Settings(
        APP_NAME="MJ-WS-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
        AI_MODEL="qwen3:14b",
    )
    app = create_app(settings=settings)

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=mock_stream_tokens),
        TestClient(app) as client,
        client.websocket_connect("/ws") as ws,
    ):
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-001",
                "session_id": "sess-1",
                "input_type": "text",
                "text": "Hello MJ",
            }
        )

        # 1. RESPONSE_START
        msg1 = ws.receive_json()
        assert msg1["type"] == "RESPONSE_START"
        assert msg1["request_id"] == "req-001"

        # 2. Collect TEXT_DELTA chunks
        collected_chunks = []
        while True:
            msg = ws.receive_json()
            if msg["type"] == "TEXT_DELTA":
                assert msg["request_id"] == "req-001"
                collected_chunks.append(msg["content"])
            elif msg["type"] == "RESPONSE_COMPLETE":
                assert msg["request_id"] == "req-001"
                break

        assert "".join(collected_chunks) == "Hello from MJ!"


def test_websocket_ai_error_event() -> None:
    """Validate that an AI error during stream yields an ERROR event to the client."""
    settings = Settings(
        APP_NAME="MJ-WS-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    async def mock_failing_stream(req, **kwargs):
        raise AIEndpointUnreachableException("Could not connect to Tailscale AI endpoint")
        yield ""  # Make it a generator

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=mock_failing_stream),
        TestClient(app) as client,
        client.websocket_connect("/ws") as ws,
    ):
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-err-01",
                "text": "Fail please",
            }
        )

        # Start event
        msg1 = ws.receive_json()
        assert msg1["type"] == "RESPONSE_START"

        # Error event
        msg2 = ws.receive_json()
        assert msg2["type"] == "ERROR"
        assert msg2["request_id"] == "req-err-01"
        assert msg2["error"]["code"] == "AI_ENDPOINT_UNREACHABLE"
        assert "Tailscale" in msg2["error"]["message"] or "connect" in msg2["error"]["message"].lower()


def test_websocket_invalid_json() -> None:
    """Validate that sending invalid JSON string yields INVALID_JSON error."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_text("not a valid json payload")
        msg = ws.receive_json()
        assert msg["type"] == "ERROR"
        assert msg["error"]["code"] == "INVALID_JSON"


def test_websocket_validation_error() -> None:
    """Validate that missing required text field in USER_INPUT yields VALIDATION_ERROR."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "USER_INPUT", "request_id": "req-bad"})
        msg = ws.receive_json()
        assert msg["type"] == "ERROR"
        assert msg["error"]["code"] == "VALIDATION_ERROR"


def test_websocket_unknown_message_type() -> None:
    """Validate that unsupported message type yields UNKNOWN_MESSAGE_TYPE."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "UNKNOWN_ACTION", "request_id": "req-unknown"})
        msg = ws.receive_json()
        assert msg["type"] == "ERROR"
        assert msg["error"]["code"] == "UNKNOWN_MESSAGE_TYPE"
