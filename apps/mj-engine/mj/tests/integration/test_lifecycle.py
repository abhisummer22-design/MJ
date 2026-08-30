"""Integration tests for application lifecycle and full request round-trips with database isolation."""

from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.main import create_app


def test_full_application_lifecycle_roundtrip() -> None:
    """Validate full application startup, endpoints execution, and shutdown."""
    settings = Settings(
        APP_NAME="MJ-Lifecycle-Test",
        APP_ENV="test",
        APP_HOST="127.0.0.1",
        APP_PORT=8765,
        LOG_LEVEL="DEBUG",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)

    # Lifespan startup triggers upon entering TestClient context
    token = app.state.token_manager.token
    with TestClient(app, headers={"X-MJ-Token": token}) as client:
        # Check health
        health_res = client.get("/health")
        assert health_res.status_code == 200
        assert health_res.json()["status"] == "ok"
        assert "X-Request-ID" in health_res.headers

        # Check status
        status_res = client.get("/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "ready"
        assert status_res.json()["environment"] == "test"

    # Lifespan shutdown triggers upon exiting context cleanly
