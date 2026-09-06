"""Data models and schemas for Windows Application Discovery and Controlled Launch."""

from typing import Any

from pydantic import BaseModel, Field, model_validator


class ApplicationRecord(BaseModel):
    """Metadata describing a discovered, trusted Windows desktop application."""

    application_id: str = Field(..., description="Unique application identifier (e.g. 'app-notepad')")
    display_name: str = Field(..., min_length=1, description="Friendly display name (e.g. 'Notepad')")
    executable_name: str = Field(..., min_length=1, description="Executable filename (e.g. 'notepad.exe')")
    executable_path: str = Field(..., min_length=1, description="Full or resolved filesystem executable path")
    source: str = Field(
        default="known_app", description="Discovery source (known_app, system_path, start_menu, registry)"
    )
    publisher: str | None = Field(default=None, description="Application publisher or vendor")
    version: str | None = Field(default=None, description="Application version string")
    install_location: str | None = Field(default=None, description="Parent installation directory")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Discovery confidence score")
    aliases: list[str] = Field(default_factory=list, description="Common alternative names or voice keywords")


class ApplicationCandidate(BaseModel):
    """Candidate match with scoring metadata during application resolution."""

    record: ApplicationRecord = Field(..., description="Discovered application record")
    score: float = Field(..., ge=0.0, le=1.0, description="Match score [0.0 - 1.0]")
    match_type: str = Field(
        ..., description="Matching strategy (exact_id, exact_name, exact_executable, normalized, alias, fuzzy)"
    )


class ResolutionResult(BaseModel):
    """Outcome of resolving an application query or identifier."""

    resolved: bool = Field(..., description="Whether a single trusted application was unambiguously resolved")
    record: ApplicationRecord | None = Field(default=None, description="Resolved application record if successful")
    candidates: list[ApplicationCandidate] = Field(default_factory=list, description="Candidate matches considered")
    is_ambiguous: bool = Field(default=False, description="True if multiple equally plausible candidates exist")
    error_code: str | None = Field(default=None, description="Error code if resolution failed")
    message: str | None = Field(default=None, description="Explanation if resolution failed or was ambiguous")


class OpenApplicationArgs(BaseModel):
    """Schema for system.open_application arguments supporting query, ID, and legacy application field."""

    query: str | None = Field(default=None, description="Application query string (e.g. 'Notepad', 'Calculator')")
    application_id: str | None = Field(
        default=None, description="Exact discovered application identifier (e.g. 'app-notepad')"
    )
    application: str | None = Field(default=None, description="Legacy application name alias parameter")
    application_name: str | None = Field(
        default=None,
        description=(
            "Alias for 'query' - the natural name an LLM function-call guesses when asked to "
            "open an application (verified live: Gemini Live sends this exact key)."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def validate_inputs(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        query = data.get("query")
        app_id = data.get("application_id")
        app = data.get("application") or data.get("application_name")

        # Fallback query if application/application_name parameter was provided
        if not query and not app_id and app:
            data["query"] = app

        target = data.get("query") or data.get("application_id") or app
        if not target or not str(target).strip():
            raise ValueError("Application query or application_id must be provided and non-empty.")

        # Validate against command injection characters
        raw_val = str(target)
        if any(c in raw_val for c in [";", "&", "|", "`", "\n", "\r"]):
            raise ValueError("Application target contains forbidden command separator characters.")

        return data


class LaunchResultData(BaseModel):
    """Structured payload describing successful or failed application launch."""

    application_id: str = Field(..., description="Identifier of the launched application")
    display_name: str = Field(..., description="Human-readable application name")
    executable_name: str = Field(..., description="Target executable name")
    executable_path: str = Field(..., description="Validated path of the executed binary")
    pid: int | None = Field(default=None, description="Process ID of the launched instance")
    status: str = Field(default="COMPLETED", description="Launch execution status")
    already_running: bool = Field(default=False, description="True if application was already running")
