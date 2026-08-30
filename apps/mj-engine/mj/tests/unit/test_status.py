"""Unit tests for the /status endpoint."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from mj.ai.base import AIHealthStatus
from mj.core.config import Settings
from mj.main import create_app


def test_status_returns_ready_and_not_configured_by_default(client: TestClient) -> None:
    """Validate GET /status returns expected payload and ai_configured=False when unconfigured."""
    response = client.get("/status")
    assert response.status_code == 200
    data = response.json()
    assert data["service"] == "mj-engine"
    assert data["environment"] == "test"
    assert data["status"] == "ready"
    assert data["ai_configured"] is False
    assert data["ai_reachable"] is False


def test_status_reports_ai_configured_when_url_provided() -> None:
    """Validate GET /status reports ai_configured=True and reachability when AI URL is provided."""
    settings = Settings(
        APP_NAME="MJ-AI-Test",
        APP_ENV="production",
        AI_BASE_URL="http://100.64.0.1:8000/v1",
        AI_API_KEY="super-secret-key-12345",
    )
    app = create_app(settings=settings)

    mock_health = AIHealthStatus(status="ONLINE", reachable=True, model="qwen3:14b")
    with patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.health_check", new_callable=AsyncMock) as mock_hc:
        mock_hc.return_value = mock_health

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as test_client:
            response = test_client.get("/status")
            assert response.status_code == 200
            data = response.json()
            assert data["ai_configured"] is True
            assert data["ai_reachable"] is True
            assert data["environment"] == "production"

            # Explicitly verify NO secrets leaked in payload or headers
            raw_text = response.text
            assert "super-secret-key-12345" not in raw_text
            assert "100.64.0.1" not in raw_text
            for header_value in response.headers.values():
                assert "super-secret-key-12345" not in header_value
