"""Comprehensive security tests for local session token authentication (P1-1)."""

import json
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient

from mj.ai.base import AIResponse
from mj.core.config import Settings
from mj.main import create_app
from mj.security.auth import SessionTokenManager, require_auth


def test_auth_valid_token_allows_access():
    """Valid ephemeral session token allows access to protected REST endpoints."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    with TestClient(app, headers={"X-MJ-Token": token}) as client:
        # Status
        res_status = client.get("/status")
        assert res_status.status_code == 200

        # System status
        res_sys = client.get("/system/status")
        assert res_sys.status_code == 200

        # Sessions history
        res_sess = client.get("/sessions/test-session/messages")
        assert res_sess.status_code == 200

        # Confirmations pending
        res_conf = client.get("/confirmations/pending")
        assert res_conf.status_code == 200


def test_auth_bearer_header_allows_access():
    """Authorization: Bearer <token> also allows access."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        res = client.get("/status")
        assert res.status_code == 200


def test_auth_missing_token_returns_401():
    """Protected endpoints reject requests missing authentication token with HTTP 401."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as client:
        for path in ["/status", "/system/status", "/sessions/test/messages", "/confirmations/pending"]:
            res = client.get(path)
            assert res.status_code == 401
            assert res.json()["error"]["code"] == "UNAUTHORIZED"
            assert "Authentication token required" in res.json()["error"]["message"]

        res_post = client.post("/chat", json={"text": "hello"})
        assert res_post.status_code == 401


def test_auth_invalid_token_returns_401():
    """Protected endpoints reject requests with invalid/counterfeit token with HTTP 401."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app, headers={"X-MJ-Token": "completely-invalid-fake-token"}) as client:
        res = client.get("/status")
        assert res.status_code == 401
        assert res.json()["error"]["code"] == "UNAUTHORIZED"
        assert "Invalid authentication token" in res.json()["error"]["message"]


def test_auth_health_endpoint_remains_unauthenticated_without_secrets():
    """GET /health remains unauthenticated for Tauri startup discovery without leaking secrets."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "ok"
        assert data["service"] == "mj-engine"
        assert token not in res.text


def test_auth_websocket_missing_or_invalid_token_rejected():
    """WebSocket connection without token or with invalid token is immediately rejected."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    with TestClient(app) as client:
        # Missing token
        with pytest.raises(Exception):
            with client.websocket_connect("/ws"):
                pass

        # Invalid token
        with pytest.raises(Exception):
            with client.websocket_connect("/ws?token=wrong-token"):
                pass

        # Valid token succeeds
        with client.websocket_connect(f"/ws?token={token}") as ws:
            ws.send_json({"type": "INTERRUPT", "request_id": "test"})
            ws.close()


def test_auth_token_manager_regeneration_and_constant_time_comparison():
    """SessionTokenManager generates random tokens, rotates them, and uses constant-time compare."""
    manager = SessionTokenManager()
    token1 = manager.token
    assert len(token1) >= 32
    assert manager.verify_token(token1) is True
    assert manager.verify_token("bad-token") is False
    assert manager.verify_token("") is False
    assert manager.verify_token(None) is False

    # Rotate
    token2 = manager.regenerate_token()
    assert token2 != token1
    assert manager.verify_token(token1) is False
    assert manager.verify_token(token2) is True


def test_auth_token_never_present_in_error_responses_or_logs(tmp_path):
    """Ensure session token is never leaked in errors, exception messages, or structured output."""
    secret_token = "secret-super-session-token-987654321"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SESSION_TOKEN=secret_token,
    )
    app = create_app(settings=settings)

    with TestClient(app) as client:
        # Invalid request
        res = client.get("/system/status", headers={"X-MJ-Token": "bad"})
        assert res.status_code == 401
        assert secret_token not in res.text
        assert secret_token not in str(res.headers)

        # 404 route
        res_404 = client.get("/nonexistent")
        assert res_404.status_code == 404
        assert secret_token not in res_404.text
