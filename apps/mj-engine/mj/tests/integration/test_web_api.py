"""Integration tests for Web Search and Browser REST API endpoints (P2-A)."""

import pytest
from starlette.testclient import TestClient

from mj.core.config import Settings
from mj.main import create_app


@pytest.fixture
def unauth_client(test_settings: Settings) -> TestClient:
    """Test client with no authentication header."""
    app = create_app(settings=test_settings)
    return TestClient(app, raise_server_exceptions=False)


def test_web_search_unauthenticated_rejected(unauth_client: TestClient):
    """POST /web/search without token returns HTTP 401."""
    res = unauth_client.post("/web/search", json={"query": "test"})
    assert res.status_code == 401


def test_web_search_authenticated_success(client: TestClient):
    """POST /web/search with token returns HTTP 200 and search result schema."""
    res = client.post(
        "/web/search",
        json={"query": "FastAPI python", "max_results": 3},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["query"] == "FastAPI python"
    assert data["status"] in ("COMPLETED", "EMPTY")
    assert "results" in data


def test_web_search_invalid_query_400(client: TestClient):
    """POST /web/search with empty query returns HTTP 422 or 400."""
    res = client.post("/web/search", json={"query": "   "})
    assert res.status_code in (400, 422)


def test_browser_action_unauthenticated_rejected(unauth_client: TestClient):
    """POST /web/browser/action without token returns HTTP 401."""
    res = unauth_client.post("/web/browser/action", json={"action": "open_url", "url": "https://example.com"})
    assert res.status_code == 401


def test_browser_action_security_block_file_scheme(client: TestClient):
    """POST /web/browser/action with file:// scheme is blocked with HTTP 403."""
    res = client.post(
        "/web/browser/action",
        json={"action": "open_url", "url": "file:///C:/Windows/System32/cmd.exe"},
    )
    assert res.status_code == 403


def test_browser_action_security_block_localhost(client: TestClient):
    """POST /web/browser/action with localhost is blocked with HTTP 403."""
    res = client.post(
        "/web/browser/action",
        json={"action": "open_url", "url": "http://127.0.0.1:8765/status"},
    )
    assert res.status_code == 403


def test_browser_status_endpoint(client: TestClient):
    """GET /web/browser/status returns engine and browser info."""
    res = client.get("/web/browser/status")
    assert res.status_code == 200
    data = res.json()
    assert data["engine"] == "playwright"
    assert data["status"] == "ready"
