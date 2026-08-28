"""Unit tests for the /health endpoint."""

from fastapi.testclient import TestClient


def test_health_returns_ok_and_service_name(client: TestClient) -> None:
    """Validate GET /health returns 200 status and correct JSON schema."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "mj-engine",
    }


def test_health_includes_request_id_header(client: TestClient) -> None:
    """Validate that GET /health response contains X-Request-ID header."""
    response = client.get("/health")
    assert "X-Request-ID" in response.headers
    assert len(response.headers["X-Request-ID"]) > 0


def test_health_preserves_client_request_id(client: TestClient) -> None:
    """Validate that incoming X-Request-ID header is echoed back."""
    custom_id = "test-custom-trace-id-12345"
    response = client.get("/health", headers={"X-Request-ID": custom_id})
    assert response.headers.get("X-Request-ID") == custom_id
