"""Data models and schemas for Windows File Explorer and System Location Navigation."""

from enum import Enum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


class TargetType(str, Enum):
    """Classification of the requested file navigation target."""

    FILE_EXPLORER = "FILE_EXPLORER"
    THIS_PC = "THIS_PC"
    DRIVE = "DRIVE"
    KNOWN_FOLDER = "KNOWN_FOLDER"
    PATH = "PATH"


class LocationRecord(BaseModel):
    """Metadata describing a validated Windows directory or virtual explorer target."""

    target_type: TargetType = Field(
        ..., description="Target category (FILE_EXPLORER, THIS_PC, DRIVE, KNOWN_FOLDER, PATH)"
    )
    name: str = Field(..., min_length=1, description="Canonical name (e.g. 'Downloads', 'This PC', 'C:')")
    raw_input: str = Field(..., description="Original raw user input string")
    normalized_target: str = Field(..., description="Normalized lookup key")
    resolved_path: str = Field(..., description="Resolved filesystem path or Windows virtual shell URI")
    display_name: str = Field(..., min_length=1, description="Friendly display label")
    is_virtual: bool = Field(default=False, description="True for virtual shell targets like This PC or root Explorer")


class LocationCandidate(BaseModel):
    """Candidate match with scoring metadata during location resolution."""

    record: LocationRecord = Field(..., description="Resolved location record")
    score: float = Field(..., ge=0.0, le=1.0, description="Match confidence score [0.0 - 1.0]")
    match_type: str = Field(
        ..., description="Matching strategy (exact_alias, drive_pattern, known_folder, absolute_path)"
    )


class LocationResolutionResult(BaseModel):
    """Outcome of resolving a file explorer / system location request."""

    resolved: bool = Field(..., description="Whether a valid location was unambiguously resolved")
    record: LocationRecord | None = Field(default=None, description="Resolved LocationRecord if successful")
    candidates: list[LocationCandidate] = Field(default_factory=list, description="Candidate matches considered")
    error_code: str | None = Field(default=None, description="Error code if resolution failed")
    message: str | None = Field(default=None, description="Explanation if resolution failed")


class OpenLocationArgs(BaseModel):
    """Schema for system location opening arguments supporting target, path, or location alias."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    target: str | None = Field(
        default=None, description="Target location (e.g. 'Downloads', 'C:', 'This PC', 'Documents')"
    )
    path: str | None = Field(default=None, description="Direct directory path alias")
    location: str | None = Field(default=None, description="Generic location name alias")

    @model_validator(mode="before")
    @classmethod
    def validate_inputs(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        target = data.get("target") or data.get("path") or data.get("location")
        if not target or not str(target).strip():
            raise ValueError("Target location must be provided and non-empty.")

        raw_str = str(target).strip()
        if any(c in raw_str for c in cls.FORBIDDEN_CHARS):
            raise ValueError("Target location contains forbidden command separator or redirection characters.")

        data["target"] = raw_str
        return data


class LocationLaunchResultData(BaseModel):
    """Structured payload describing successful or failed location launch."""

    target_type: str = Field(
        ..., description="Classification of target (FILE_EXPLORER, THIS_PC, DRIVE, KNOWN_FOLDER, PATH)"
    )
    target: str = Field(..., description="Target name or query")
    display_name: str = Field(..., description="Human-friendly label")
    resolved_path: str = Field(..., description="Resolved local filesystem path or shell CLSID")
    pid: int | None = Field(default=None, description="Process ID of the Explorer instance")
    status: str = Field(default="COMPLETED", description="Execution status")
    started: bool = Field(default=True, description="Whether the Explorer window opened successfully")
