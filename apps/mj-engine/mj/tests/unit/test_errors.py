"""Unit tests for centralized error handling and response formatting."""

from fastapi import APIRouter
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.core.errors import InvalidRequestException, ResourceNotFoundException
from mj.main import create_app


def test_404_returns_structured_error_format(client: TestClient) -> None:
    """Validate that nonexistent routes return standardized JSON error format."""
    response = client.get("/nonexistent-endpoint-12345")
    assert response.status_code == 404
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == "NOT_FOUND"
    assert "Not Found" in data["error"]["message"]
    assert "request_id" in data["error"]
    assert data["error"]["request_id"] is not None


def test_custom_mj_exception_handler() -> None:
    """Validate that custom MJEngineException returns structured error format and status code."""
    test_router = APIRouter()

    @test_router.get("/test-invalid")
    async def trigger_invalid():
        raise InvalidRequestException("Invalid payload parameter provided")

    @test_router.get("/test-not-found")
    async def trigger_not_found():
        raise ResourceNotFoundException("Tool target not found")

    settings = Settings(APP_NAME="MJ-Error-Test", APP_ENV="test")
    app = create_app(settings=settings)
    app.include_router(test_router)

    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as test_client:
        # Test 400 InvalidRequest
        res1 = test_client.get("/test-invalid", headers={"X-Request-ID": "trace-400"})
        assert res1.status_code == 400
        data1 = res1.json()
        assert data1["error"]["code"] == "INVALID_REQUEST"
        assert data1["error"]["message"] == "Invalid payload parameter provided"
        assert data1["error"]["request_id"] == "trace-400"

        # Test 404 ResourceNotFound
        res2 = test_client.get("/test-not-found", headers={"X-Request-ID": "trace-404"})
        assert res2.status_code == 404
        data2 = res2.json()
        assert data2["error"]["code"] == "NOT_FOUND"
        assert data2["error"]["message"] == "Tool target not found"
        assert data2["error"]["request_id"] == "trace-404"
