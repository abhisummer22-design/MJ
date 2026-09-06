"""Data models and schemas for Controlled File & Folder Search."""

from enum import Enum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


class SearchObjectType(str, Enum):
    """Target object classification for filesystem search."""

    FILE = "file"
    FOLDER = "folder"
    BOTH = "both"


class SearchResultItem(BaseModel):
    """Structured record representing a single matched filesystem object."""

    result_id: str = Field(..., description="Unique identifier for the search result item")
    name: str = Field(..., min_length=1, description="Base filename or folder name")
    path: str = Field(..., min_length=1, description="Absolute normalized path to the file or directory")
    type: str = Field(..., description="Type of object ('file' or 'folder')")
    extension: str | None = Field(default=None, description="File extension with leading dot (e.g. '.pdf') or None")
    size: int | None = Field(default=None, description="File size in bytes (None for directories)")
    modified_at: str | None = Field(default=None, description="ISO-8601 formatted last modification timestamp")
    created_at: str | None = Field(default=None, description="ISO-8601 formatted creation timestamp")
    source: str = Field(default="windows_filesystem", description="Originating search provider source")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Match relevance score [0.0 - 1.0]")
    verified: bool = Field(default=True, description="Whether post-search filesystem existence was verified")


class SearchObservationSummary(BaseModel):
    """Observation summary metadata for verification and execution logging."""

    scope: str = Field(..., description="Scope queried")
    query: str = Field(..., description="Normalized search term")
    matches_found: int = Field(..., description="Total candidate matches found before truncation")
    verified: int = Field(..., description="Number of results verified on disk")
    truncated: bool = Field(default=False, description="Whether results were truncated due to limit")
    duration_ms: float = Field(..., description="Search elapsed time in milliseconds")


class SearchResultPayload(BaseModel):
    """Structured response payload returned by system.search_files tool."""

    query: str = Field(..., description="Original or normalized search query")
    scope: str = Field(..., description="Requested search scope label or path")
    resolved_scope_path: str = Field(..., description="Actual absolute directory path searched")
    file_type: str = Field(default="both", description="Object type filter ('file', 'folder', 'both')")
    extension: str | None = Field(default=None, description="Applied file extension filter")
    total_matches: int = Field(..., description="Total matches discovered")
    returned_matches: int = Field(..., description="Number of results returned in this response")
    truncated: bool = Field(default=False, description="True if total_matches exceeds limit")
    results: list[SearchResultItem] = Field(default_factory=list, description="Ranked and verified result items")
    duration_ms: float = Field(default=0.0, description="Execution time in milliseconds")


class SearchFilesArgs(BaseModel):
    """Schema for system.search_files arguments."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    query: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Search term, filename, folder name, or pattern (e.g. 'report.pdf', 'AIQA', '*.xlsx')",
    )
    scope: str | None = Field(
        default="Downloads",
        description="Search scope root (e.g. 'Downloads', 'Desktop', 'Documents', 'C:', 'D:', or custom directory)",
    )
    path: str | None = Field(
        default=None,
        description=(
            "Alias for 'scope' - the natural name an LLM function-call guesses for a search "
            "directory (verified live: Gemini Live sends this exact key)."
        ),
    )
    file_type: str = Field(
        default="both",
        description="Filter by object type: 'file', 'folder', or 'both' (default)",
    )
    extension: str | None = Field(
        default=None,
        description="Optional extension filter (e.g. '.pdf', 'pdf', '.xlsx', 'docx')",
    )
    limit: int = Field(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of results to return (bounded between 1 and 100)",
    )
    created_after: str | None = Field(default=None, description="Optional ISO-8601 date lower bound for creation time")
    created_before: str | None = Field(default=None, description="Optional ISO-8601 date upper bound for creation time")
    modified_after: str | None = Field(default=None, description="Optional ISO-8601 date lower bound for modified time")
    modified_before: str | None = Field(
        default=None, description="Optional ISO-8601 date upper bound for modified time"
    )

    @model_validator(mode="before")
    @classmethod
    def validate_inputs(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        query = data.get("query")
        if query is None or not str(query).strip():
            raise ValueError("Search query must be provided and non-empty.")

        q_str = str(query).strip()
        if any(c in q_str for c in cls.FORBIDDEN_CHARS):
            raise ValueError("Search query contains forbidden command separator or redirection characters.")

        data["query"] = q_str

        # Validate scope string if present ('path'/'location'/'folder'/'directory' are accepted
        # aliases for 'scope' - verified live: Gemini Live sends 'location' as often as 'path'
        # for the same request, so both must be handled.
        scope = (
            data.get("scope") or data.get("path") or data.get("location") or data.get("folder") or data.get("directory")
        )
        if scope is not None:
            scope_str = str(scope).strip()
            if any(c in scope_str for c in cls.FORBIDDEN_CHARS):
                raise ValueError("Search scope contains forbidden command separator or redirection characters.")
            data["scope"] = scope_str if scope_str else "Downloads"
        else:
            data["scope"] = "Downloads"

        # Normalize file_type
        ft = str(data.get("file_type", "both")).strip().lower()
        if ft not in {"file", "folder", "both", "all", "dir", "directory"}:
            raise ValueError(f"Invalid file_type '{ft}'. Allowed values: 'file', 'folder', 'both'.")
        if ft in {"dir", "directory"}:
            ft = "folder"
        elif ft == "all":
            ft = "both"
        data["file_type"] = ft

        # Normalize extension if present
        ext = data.get("extension")
        if ext is not None and str(ext).strip():
            ext_clean = str(ext).strip().lower()
            if any(c in ext_clean for c in cls.FORBIDDEN_CHARS):
                raise ValueError("Extension filter contains forbidden characters.")
            if not ext_clean.startswith(".") and not ext_clean.startswith("*."):
                ext_clean = f".{ext_clean}"
            elif ext_clean.startswith("*."):
                ext_clean = ext_clean[1:]
            data["extension"] = ext_clean

        # Validate limit
        limit_val = data.get("limit", 20)
        try:
            limit_int = int(limit_val)
            if limit_int < 1 or limit_int > 100:
                raise ValueError("Search limit must be between 1 and 100.")
            data["limit"] = limit_int
        except (TypeError, ValueError) as err:
            raise ValueError("Search limit must be an integer between 1 and 100.") from err

        return data
