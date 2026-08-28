"""Application configuration and settings management using Pydantic Settings."""

from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application configuration for MJ Engine."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core Application Settings
    APP_NAME: str = Field(default="MJ", description="Name of the application")
    APP_ENV: str = Field(default="development", description="Application runtime environment")
    APP_HOST: str = Field(default="127.0.0.1", description="Host address to bind the API server")
    APP_PORT: int = Field(default=8765, description="Port to bind the API server")
    LOG_LEVEL: str = Field(default="INFO", description="Application logging level")

    # Database Settings (Async SQLite via SQLAlchemy)
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./data/mj.db",
        description="Async SQLAlchemy database connection string",
    )

    # CORS Settings
    ALLOWED_ORIGINS: list[str] | str = Field(
        default=[
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "tauri://localhost",
        ],
        description="Allowed CORS origins",
    )

    # AI Provider Settings
    AI_BASE_URL: str | None = Field(default=None, description="Base URL for OpenAI-compatible endpoint")
    AI_API_KEY: str | None = Field(default=None, description="API key for AI endpoint")
    AI_MODEL: str | None = Field(default=None, description="Default model identifier")
    AI_TIMEOUT: int = Field(default=30, description="Request timeout in seconds")
    AI_MAX_RETRIES: int = Field(default=2, description="Maximum retry attempts for AI requests")

    @model_validator(mode="after")
    def isolate_test_database(self) -> "Settings":
        """Enforce in-memory database isolation when running in test environment."""
        if self.APP_ENV == "test" and self.DATABASE_URL == "sqlite+aiosqlite:///./data/mj.db":
            self.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        return self

    @property
    def is_ai_configured(self) -> bool:
        """Indicate whether AI provider configuration is present without revealing values."""
        return bool(self.AI_BASE_URL and self.AI_BASE_URL.strip())

    @property
    def cors_origins(self) -> list[str]:
        """Return CORS allowed origins as a clean list of strings."""
        if isinstance(self.ALLOWED_ORIGINS, str):
            return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]
        return list(self.ALLOWED_ORIGINS)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
