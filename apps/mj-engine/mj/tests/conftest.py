"""Global pytest configuration and fixtures with complete database isolation."""

import os
from collections.abc import Generator

# Must be set before anything imports and caches Settings. Code paths that reach for
# ambient settings rather than the app's injected ones (the task planner's AI provider
# lookup, for one) would otherwise pick up the developer's real .env and make live
# calls to Groq/Gemini during the test run.
os.environ["APP_ENV"] = "test"

import pytest
from fastapi.testclient import TestClient

from mj.core.config import Settings, get_settings
from mj.main import create_app

get_settings.cache_clear()


@pytest.fixture
def test_settings() -> Settings:
    """Provide a predictable, isolated test settings instance."""
    return Settings(
        APP_NAME="MJ-Test",
        APP_ENV="test",
        APP_HOST="127.0.0.1",
        APP_PORT=8765,
        LOG_LEVEL="DEBUG",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL=None,
        AI_API_KEY=None,
    )


@pytest.fixture
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    """Provide a TestClient instance with test settings and valid session token."""
    app = create_app(settings=test_settings)
    # Clear cache before yielding
    get_settings.cache_clear()
    token_mgr = getattr(app.state, "token_manager", None)
    headers = {"X-MJ-Token": token_mgr.token} if token_mgr else {}
    with TestClient(app, headers=headers, raise_server_exceptions=False) as c:
        yield c
    get_settings.cache_clear()
