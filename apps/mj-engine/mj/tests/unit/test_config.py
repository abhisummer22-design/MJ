"""Unit tests for configuration system and settings loading."""

import os
from unittest.mock import patch

from mj.core.config import Settings


def test_default_settings() -> None:
    """Validate baseline default configuration values.

    Ambient environment is cleared as well as the env file: this asserts what the
    defaults are, so it must not inherit whatever the test runner or developer shell
    happens to export (conftest sets APP_ENV=test for the suite).
    """
    with patch.dict(os.environ, {}, clear=True):
        settings = Settings(_env_file=None)
    assert settings.APP_NAME == "MJ"
    assert settings.APP_ENV == "development"
    assert settings.APP_HOST == "127.0.0.1"
    assert settings.APP_PORT == 8765
    assert settings.LOG_LEVEL == "INFO"
    assert settings.AI_TIMEOUT == 30
    assert settings.AI_MAX_RETRIES == 2
    assert settings.AI_BASE_URL is None
    assert settings.AI_API_KEY is None
    assert settings.AI_MODEL is None
    assert settings.is_ai_configured is False


def test_environment_variable_overrides() -> None:
    """Validate that environment variables properly override defaults."""
    env_vars = {
        "APP_NAME": "MJ-Custom",
        "APP_ENV": "staging",
        "APP_HOST": "0.0.0.0",
        "APP_PORT": "9000",
        "LOG_LEVEL": "DEBUG",
        "AI_BASE_URL": "https://custom-ai.local/v1",
        "AI_TIMEOUT": "45",
        "AI_MAX_RETRIES": "5",
    }
    with patch.dict(os.environ, env_vars, clear=False):
        settings = Settings(_env_file=None)
        assert settings.APP_NAME == "MJ-Custom"
        assert settings.APP_ENV == "staging"
        assert settings.APP_HOST == "0.0.0.0"
        assert settings.APP_PORT == 9000
        assert settings.LOG_LEVEL == "DEBUG"
        assert settings.AI_BASE_URL == "https://custom-ai.local/v1"
        assert settings.AI_TIMEOUT == 45
        assert settings.AI_MAX_RETRIES == 5
        assert settings.is_ai_configured is True


def test_cors_origins_parsing_from_string() -> None:
    """Validate that comma-separated ALLOWED_ORIGINS string is properly parsed into a list."""
    with patch.dict(os.environ, {"ALLOWED_ORIGINS": "http://localhost:3000, https://mj.internal"}, clear=False):
        settings = Settings(_env_file=None)
        assert settings.cors_origins == ["http://localhost:3000", "https://mj.internal"]


def test_missing_optional_ai_config_is_safe() -> None:
    """Validate that omitting all AI configuration is valid and safe."""
    settings = Settings(
        _env_file=None,
        AI_BASE_URL=None,
        AI_API_KEY=None,
        AI_MODEL=None,
    )
    assert settings.is_ai_configured is False
