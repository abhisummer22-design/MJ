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

    # Session Log Settings
    SESSION_LOG_PATH: str = Field(
        default="logs/session.log",
        description="File path for recording session IDs and session lifecycle activity",
    )

    # Security & Local API Authentication Settings
    SESSION_TOKEN: str | None = Field(
        default=None,
        description="Ephemeral cryptographic session token. Auto-generated at startup if None.",
    )
    REQUIRE_AUTH: bool = Field(
        default=True,
        description="Enforce authentication token requirement on protected endpoints.",
    )
    SESSION_TOKEN_PATH: str = Field(
        default="data/.session_token",
        description="File path where the ephemeral runtime session token is stored for local IPC.",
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
    AI_HISTORY_LIMIT: int = Field(
        default=20,
        gt=0,
        description="How many of the most recent conversation messages are sent as context",
    )
    AI_MAX_TOKENS: int = Field(
        default=2048,
        gt=0,
        description=(
            "Completion token budget sent with every AI request. Must be large enough that "
            "a reasoning model's internal monologue plus its answer both fit, otherwise the "
            "answer is cut off mid-sentence."
        ),
    )

    # AI Fallback Providers - used when the primary AI_BASE_URL endpoint is unreachable
    # (e.g. the local self-hosted gateway isn't running). Each is optional independently;
    # only providers with an API key set are added to the fallback chain.
    AI_GROQ_API_KEY: str | None = Field(default=None, description="API key for Groq Cloud fallback")
    AI_GROQ_BASE_URL: str = Field(
        default="https://api.groq.com/openai/v1",
        description="Groq OpenAI-compatible base URL",
    )
    AI_GROQ_MODEL: str = Field(default="openai/gpt-oss-120b", description="Groq fallback model identifier")

    AI_GEMINI_API_KEY: str | None = Field(default=None, description="API key for Google Gemini fallback")
    AI_GEMINI_BASE_URL: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta/openai",
        description="Gemini OpenAI-compatible base URL",
    )
    AI_GEMINI_MODEL: str = Field(default="gemini-3.6-flash", description="Gemini fallback model identifier")

    AI_PROVIDER_ORDER: str = Field(
        default="primary,groq,gemini",
        description=(
            "Comma-separated try-order for AI providers, e.g. 'gemini,groq,primary' to try "
            "Gemini first. 'primary' names the local self-hosted gateway slot specifically - "
            "it's a fixed identifier, not a claim about position. A named provider with no "
            "key configured (groq/gemini) is skipped; unknown names are ignored."
        ),
    )

    # Gmail Settings (Phase 4)
    # These are OAuth *client* credentials identifying MJ to Google, not the user's own
    # account credentials - MJ never sees those. They come from a Desktop-app OAuth client
    # the user creates in the Google Cloud console, which is a step nothing here can do on
    # their behalf. The resulting per-account authorization lives in its own file
    # (see mj.gmail.token_store), not here.
    GMAIL_CLIENT_ID: str | None = Field(default=None, description="Google OAuth client ID for Gmail access")
    GMAIL_CLIENT_SECRET: str | None = Field(default=None, description="Google OAuth client secret for Gmail access")

    # Browser Automation Settings (Phase 2.16)
    BROWSER_TYPE: str = Field(
        default="chromium",
        description="Browser engine to launch for browser automation (chromium, msedge)",
    )
    BROWSER_HEADLESS: bool = Field(
        default=False,
        description=(
            "Whether to run browser sessions in headless mode. Defaults to visible "
            "(headful): when the user asks MJ to open a site, they expect to see the "
            "browser doing it, not have it succeed invisibly in the background."
        ),
    )
    BROWSER_USER_DATA_DIR: str | None = Field(
        default=None,
        description="Custom profile directory for persistent browser sessions",
    )
    BROWSER_STARTUP_TIMEOUT_SECONDS: float = Field(
        default=30.0,
        gt=0,
        description="Timeout in seconds for launching and initializing browser session",
    )
    BROWSER_ACTION_TIMEOUT_MS: int = Field(
        default=15000,
        gt=0,
        description="Default timeout in milliseconds for browser operations",
    )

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
