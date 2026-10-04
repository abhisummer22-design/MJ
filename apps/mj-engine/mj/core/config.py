"""Application configuration and settings management using Pydantic Settings."""

import json
import os
import re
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

    # Document retrieval (RAG over the user's own files on disk)
    #
    # Nothing here is on by default that costs anything: with DOCUMENT_ROOTS empty there is no
    # corpus, `scripts/index_documents.py` has to be run first, and until it is, retrieval costs a
    # single "is the index empty?" read per turn and returns nothing.
    DOCUMENT_RAG_ENABLED: bool = Field(
        default=True,
        description=(
            "Whether a turn may look up passages from indexed files on this PC. Turning this off "
            "makes MJ answer without any document context; the index itself is left alone."
        ),
    )
    DOCUMENT_ROOTS: str = Field(
        default="",
        description=(
            "Folders whose files MJ may read and index, separated by ',' or ';' or newlines, or a "
            "JSON list string. Paths are resolved and compared case-insensitively on Windows. "
            "Nothing outside these folders is ever opened, and a link pointing out of them is not "
            "followed - the roots are a hard boundary, not a starting point for a wider walk."
        ),
    )
    DOCUMENT_EXTENSIONS: str = Field(
        default=(
            ".md,.markdown,.txt,.py,.pyi,.json,.yaml,.yml,.toml,.csv,.tsv,.ini,.cfg,.conf,.env.example,"
            ".log,.rst,.js,.jsx,.mjs,.ts,.tsx,.html,.htm,.css,.sql,.sh,.ps1,.xml,.srt,.vtt"
        ),
        description=(
            "Extensions the indexer will read, comma-separated and each starting with a dot. Plain "
            "text only: PDF and DOCX need a parser this project does not depend on, and guessing at "
            "binary content produces passages nobody can trust."
        ),
    )
    DOCUMENT_MAX_FILE_BYTES: int = Field(
        default=2_000_000,
        gt=0,
        description=(
            "Files larger than this are skipped and reported. A whole log or dump in one passage "
            "would be indexed and never usefully retrieved."
        ),
    )
    DOCUMENT_CHUNK_CHARS: int = Field(
        default=1200,
        gt=0,
        description=(
            "Target characters per passage. Sized to the embedding model's window: the local "
            "MiniLM takes 512 tokens, and English prose runs about 3.5 characters to a token, so "
            "1200 characters is roughly 340 tokens and the vector describes the whole passage "
            "rather than its first half."
        ),
    )
    DOCUMENT_CHUNK_MAX_CHARS: int = Field(
        default=1800,
        gt=0,
        description=(
            "Hard ceiling per passage, not counting the overlap a passage carries from the one "
            "before it. 1800 characters is about 510 tokens - the edge of the model's window. A "
            "single line longer than this becomes a passage of its own rather than being cut in "
            "half, because half a line of source code is not a readable citation."
        ),
    )
    DOCUMENT_CHUNK_OVERLAP_CHARS: int = Field(
        default=200,
        ge=0,
        description=(
            "Characters of the previous passage repeated at the start of the next, counted in whole "
            "lines. Enough that a sentence spanning a boundary is still fully present in one "
            "passage; the retrieval step drops a passage that overlaps one it already returned, so "
            "the repetition costs nothing at answer time."
        ),
    )
    DOCUMENT_TOP_K: int = Field(
        default=3,
        gt=0,
        description=(
            "How many passages a turn may be shown. Three at ~1200 characters is about 1k tokens, "
            "which fits the room an 8192-token context leaves after the system prompt and tool "
            "catalogue. More would crowd out the conversation itself."
        ),
    )
    DOCUMENT_MIN_SIMILARITY: float = Field(
        default=0.30,
        ge=0.0,
        le=1.0,
        description=(
            "Floor a passage's blended score must clear to be shown at all; below it, nothing is "
            "returned. Measured against the local model on a labelled 22-query corpus: at 0.30 it "
            "retrieved 12 of the 16 questions a passage really answered and none of the 6 that "
            "nothing answered. Raise it to be stricter and lose real passages; lower it and start "
            "injecting untrusted text that is not about the question."
        ),
    )
    DOCUMENT_MAX_PASSAGE_CHARS: int = Field(
        default=1600,
        gt=0,
        description=(
            "Cap on the passage text actually put in the prompt. Truncation is marked in the block "
            "so the model is never shown a half sentence as if it were the whole passage."
        ),
    )
    DOCUMENT_MAX_PASSAGE_TOTAL_CHARS: int = Field(
        default=4000,
        gt=0,
        description="Cap on all passage text in one turn, so a long conversation cannot be crowded out.",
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

    @property
    def document_root_paths(self) -> list[Path]:
        """The configured index roots as resolved absolute paths, in the order they were configured.

        Accepts a JSON list or a string separated by commas, semicolons or newlines. Commas and
        semicolons are both tried rather than picking one, because the obvious separator is wrong on
        one platform or the other: `os.pathsep` is `;` on Windows and `:`, which would split every
        POSIX path in half. A Windows directory name may still contain a comma or a semicolon; such
        a root has to be passed to `scripts/index_documents.py` on the command line instead, and
        that is stated in the setting's description rather than left as a surprise.
        """
        raw = self.DOCUMENT_ROOTS
        if isinstance(raw, (list, tuple)):
            parts: list[str] = [str(item) for item in raw]
        else:
            text = str(raw).strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                except ValueError:
                    parsed = None
                parts = [str(item) for item in parsed] if isinstance(parsed, list) else []
            else:
                parts = re.split(r"[,;\r\n]+", text)

        roots: list[Path] = []
        seen: set[str] = set()
        for part in parts:
            candidate = part.strip().strip('"').strip("'").strip()
            if not candidate:
                continue
            try:
                resolved = Path(candidate).expanduser().resolve()
            except OSError:
                # An unusable path is reported by the index command, not by importing Settings.
                continue
            # Case-insensitively on Windows, where C:\Notes and C:\NOTES are one folder; a repeated
            # root would otherwise be walked twice and every file indexed under itself.
            key = str(resolved).casefold() if os.name == "nt" else str(resolved)
            if key in seen:
                continue
            seen.add(key)
            roots.append(resolved)
        return roots

    @property
    def document_extension_set(self) -> set[str]:
        """Configured extensions, lower-cased and each with its leading dot."""
        wanted = {part.strip().lower() for part in str(self.DOCUMENT_EXTENSIONS).split(",")}
        return {part if part.startswith(".") else f".{part}" for part in wanted if part}


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
