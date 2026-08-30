"""Unit tests for the /chat endpoint with database isolation."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from mj.ai.base import AIResponse
from mj.core.config import Settings
from mj.core.errors import AIAuthException, AIEndpointUnreachableException
from mj.main import create_app


def test_chat_success_returns_assistant_message() -> None:
    """Validate POST /chat returns assistant role and generated text."""
    settings = Settings(
        APP_NAME="MJ-Chat-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
        AI_MODEL="qwen3:14b",
    )
    app = create_app(settings=settings)

    mock_ai_response = AIResponse(
        content="Namaste! MJ Engine is ready to assist.",
        model="qwen3:14b",
        finish_reason="stop",
    )

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_generate:
        mock_generate.return_value = mock_ai_response

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            resp = client.post(
                "/chat",
                json={"text": "Hello MJ", "session_id": "test-sess", "input_type": "text"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["message"]["role"] == "assistant"
            assert data["message"]["content"] == "Namaste! MJ Engine is ready to assist."
            assert data["model"] == "qwen3:14b"
            assert data["finish_reason"] == "stop"


def test_chat_empty_text_returns_400_or_422(client: TestClient) -> None:
    """Validate POST /chat rejects empty string."""
    resp = client.post("/chat", json={"text": "", "session_id": "test"})
    assert resp.status_code in (400, 422)
    assert "error" in resp.json()


def test_chat_ai_unreachable_returns_503() -> None:
    """Validate POST /chat maps unreachable AI endpoint to 503 error JSON."""
    settings = Settings(
        APP_NAME="MJ-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.side_effect = AIEndpointUnreachableException("AI endpoint is unreachable. Ensure Tailscale is active.")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            resp = client.post("/chat", json={"text": "Hello MJ"})
            assert resp.status_code == 503
            data = resp.json()
            assert data["error"]["code"] == "AI_ENDPOINT_UNREACHABLE"
            assert "unreachable" in data["error"]["message"].lower()


def test_chat_ai_auth_failure_returns_401() -> None:
    """Validate POST /chat maps auth failure to 401 error JSON."""
    settings = Settings(
        APP_NAME="MJ-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.local/v1",
    )
    app = create_app(settings=settings)

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.side_effect = AIAuthException("Invalid API key")

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            resp = client.post("/chat", json={"text": "Hello MJ"})
            assert resp.status_code == 401
            data = resp.json()
            assert data["error"]["code"] == "AI_AUTH_FAILED"
