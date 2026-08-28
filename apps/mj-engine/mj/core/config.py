"""Application configuration and settings management."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for MJ Engine loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Service configuration
    SERVICE_NAME: str = Field(default="mj-engine", description="Name of the backend service")
    HOST: str = Field(default="127.0.0.1", description="Host address to bind the API server")
    PORT: int = Field(default=8000, description="Port to bind the API server")
    DEBUG: bool = Field(default=False, description="Enable debug mode")

    # AI Provider configuration (for future phases)
    AI_BASE_URL: str | None = Field(default=None, description="Base URL for OpenAI-compatible endpoint")
    AI_API_KEY: str | None = Field(default=None, description="API key for AI endpoint")
    AI_MODEL: str | None = Field(default=None, description="Default model identifier")
    AI_TIMEOUT: int = Field(default=30, description="Request timeout in seconds")
    AI_MAX_RETRIES: int = Field(default=2, description="Maximum retry attempts for AI requests")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
