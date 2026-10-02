"""Application configuration and settings management using Pydantic Settings."""

import tempfile
from functools import lru_cache
from pathlib import Path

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

    AI_REASONING_EFFORT: str | None = Field(
        default="none",
        description=(
            "How much hidden 'thinking' to ask reasoning-capable models for, sent as the OpenAI-style "
            "`reasoning_effort` field on every AI request: none, minimal, low, medium or high. 'none' skips "
            "the thinking pass, which is what turns a ~5s reply into a ~0.5s one on a local Qwen3 (measured "
            "against Ollama). A provider that rejects the value is retried once without it, then left alone. "
            "Empty sends nothing."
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
    AI_GROQ_REASONING_EFFORT: str | None = Field(
        default="low",
        description=(
            "Overrides AI_REASONING_EFFORT for Groq, whose gpt-oss models take low, medium or high but not "
            "'none'. Empty sends nothing to Groq."
        ),
    )

    AI_GEMINI_API_KEY: str | None = Field(default=None, description="API key for Google Gemini fallback")
    AI_GEMINI_BASE_URL: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta/openai",
        description="Gemini OpenAI-compatible base URL",
    )
    AI_GEMINI_MODEL: str = Field(default="gemini-3.6-flash", description="Gemini fallback model identifier")
    AI_GEMINI_REASONING_EFFORT: str | None = Field(
        default="low",
        description=(
            "Overrides AI_REASONING_EFFORT for Gemini. Gemini 3 and 2.5 Pro cannot turn thinking off, and "
            "the OpenAI layer refuses 'none' for them, so 'low' - the least every current model accepts - "
            "is the default. Empty sends nothing to Gemini."
        ),
    )

    AI_VOICE_MODEL: str | None = Field(
        default=None,
        description=(
            "Gemini Live model for voice mode. Empty keeps mj.voice.live_session.VOICE_MODEL "
            "(gemini-2.5-flash-native-audio-latest), which the voice latency was tuned on. A Gemini 3 Live model "
            "(gemini-3.8-live) is an experiment: it is sent no thinking_config and its latency has to be measured "
            "again."
        ),
    )
    VOICE_FLUSH_AFTER_SPEECH: bool = Field(
        default=True,
        description=(
            "Tell Gemini Live that the audio stream has paused once the user has stopped speaking, so that it "
            "answers at once instead of waiting for its own end-of-speech decision. False leaves that decision "
            "to Live's voice activity detection alone."
        ),
    )

    AI_PROVIDER_ORDER: str = Field(
        default="primary,groq,gemini",
        description=(
            "Comma-separated try-order for AI providers, e.g. 'gemini,primary' to try "
            "Gemini first. 'primary' names the local self-hosted gateway slot specifically - "
            "it's a fixed identifier, not a claim about position. A named provider with no "
            "key configured (groq/gemini) is skipped; unknown names are ignored."
        ),
    )

    # Text-chat tool calling (mj.agent.llm_turn)
    AGENT_LLM_ROUTING: str = Field(
        default="auto",
        description=(
            "Whether the AI model chooses which PC tool to run for a chat message, the way voice already does. "
            "'auto' uses it whenever an AI endpoint is configured, 'on' forces it, 'off' keeps the keyword "
            "router only. If the model cannot be reached in time, or cannot call functions, the keyword "
            "router handles the message either way."
        ),
    )
    AGENT_LLM_ROUTER_TIMEOUT: float = Field(
        default=12.0,
        ge=1.0,
        le=120.0,
        description=(
            "Seconds to wait for the model's first word before falling back to the keyword router. A local "
            "model that has been unloaded can take longer than this to wake up; a control command should not."
        ),
    )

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

    # Screenshots
    SCREENSHOT_DIR: str | None = Field(
        default=None,
        description="Folder that screenshots are saved in. Leave empty for Pictures\\Screenshots.",
    )

    # Confirmations
    CONFIRMATION_SWEEP_SECONDS: float = Field(
        default=30.0,
        ge=0,
        description=(
            "How often the engine looks for confirmations nobody answered in time, marks them expired and lets "
            "the task that was waiting for them go. 0 turns the sweep off (tests do, unless they ask for it)."
        ),
    )

    @model_validator(mode="after")
    def isolate_test_database(self) -> "Settings":
        """Enforce in-memory database isolation when running in test environment."""
        if self.APP_ENV == "test" and self.DATABASE_URL == "sqlite+aiosqlite:///./data/mj.db":
            self.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        return self

    @model_validator(mode="after")
    def isolate_test_session_log(self) -> "Settings":
        """Keep the test suite out of the live session log.

        `SESSION_LOG_PATH` defaults to a path relative to the working directory, and the engine is
        normally started from the repository root - which is also how CI invokes pytest. So every
        test run appended to the real `logs/session.log` of the machine. That file reached 828 MB of
        fixture traffic ("persisted-session", "confirm-session"), and it did not merely waste space:
        it destroyed the evidence of a live incident, because a runaway turn's log entries were
        overwritten by the next test run before anyone looked.

        Redirected rather than disabled, so tests that assert on logged activity keep working. Only
        the default is redirected - a test or a caller that asks for a specific path gets it.
        """
        if self.APP_ENV == "test" and self.SESSION_LOG_PATH == "logs/session.log":
            self.SESSION_LOG_PATH = str(Path(tempfile.gettempdir()) / "mj-test-session.log")
        return self

    @model_validator(mode="after")
    def keep_background_sweeps_out_of_tests(self) -> "Settings":
        """A test that wants the confirmation sweep says so; the rest must not have a timer running behind them."""
        if self.APP_ENV == "test" and "CONFIRMATION_SWEEP_SECONDS" not in self.model_fields_set:
            self.CONFIRMATION_SWEEP_SECONDS = 0.0
        return self

    @property
    def is_ai_configured(self) -> bool:
        """Indicate whether AI provider configuration is present without revealing values."""
        return bool(self.AI_BASE_URL and self.AI_BASE_URL.strip())

    def reasoning_effort_for(self, provider: str) -> str | None:
        """The `reasoning_effort` to send to `provider` ('primary', 'groq' or 'gemini'), or None for nothing.

        A provider-specific setting wins over AI_REASONING_EFFORT, and an empty one means "send this
        provider nothing", which is different from leaving it unset (inherit).
        """
        overrides = {"groq": self.AI_GROQ_REASONING_EFFORT, "gemini": self.AI_GEMINI_REASONING_EFFORT}
        override = overrides.get(provider)
        value = self.AI_REASONING_EFFORT if override is None else override
        return (value or "").strip().lower() or None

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
