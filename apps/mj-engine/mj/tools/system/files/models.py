"""Data models and schemas for Controlled File Operations (Phase 2.12)."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class FileOperationType(str, Enum):
    """Supported filesystem mutation operations."""

    RENAME = "rename"
    COPY = "copy"
    MOVE = "move"
    DELETE = "delete"


OPERATION_ALIASES: dict[str, FileOperationType] = {
    "rename": FileOperationType.RENAME,
    "ren": FileOperationType.RENAME,
    "name": FileOperationType.RENAME,
    "naam badlo": FileOperationType.RENAME,
    "badlo": FileOperationType.RENAME,
    "copy": FileOperationType.COPY,
    "cp": FileOperationType.COPY,
    "duplicate": FileOperationType.COPY,
    "move": FileOperationType.MOVE,
    "mv": FileOperationType.MOVE,
    "shift": FileOperationType.MOVE,
    "transfer": FileOperationType.MOVE,
    "delete": FileOperationType.DELETE,
    "del": FileOperationType.DELETE,
    "remove": FileOperationType.DELETE,
    "rm": FileOperationType.DELETE,
    "erase": FileOperationType.DELETE,
    "hatao": FileOperationType.DELETE,
    "mitao": FileOperationType.DELETE,
    "khatam": FileOperationType.DELETE,
}
"""Every spelling `operation` accepts, mapped to what it actually does.

This map is the authority, not a convenience: `operation` is a required enum, so the only ways to
reach DELETE are the keys below that map to it. Anything the security layer needs to know about
destructive operations must be derived from here rather than restated, or the two drift and a
destructive spelling stops being recognised as dangerous.
"""

DELETE_OPERATION_SPELLINGS: frozenset[str] = frozenset(
    alias for alias, operation in OPERATION_ALIASES.items() if operation is FileOperationType.DELETE
)
"""The subset of `OPERATION_ALIASES` that destroys the source. Derived, never written by hand."""


def operation_spellings(value: Any) -> frozenset[str]:
    """Every spelling that names the operation `value` stands for, lowercased.

    `value` is whatever the caller happens to be holding, and there are two of those: the raw string a
    model or an HTTP request carries, and the `FileOperationType` member pydantic has already validated it
    into. `str()` cannot tell them apart - on 3.12 `str(FileOperationType.DELETE)` is
    `'FileOperationType.DELETE'`, so anything comparing that against a set of spellings misses every
    validated call while passing every raw one. That is why a security check written this way survives a
    test that only feeds it strings.

    So the enum's own value and name are both taken, which covers the member whichever way the enum is
    defined, and everything else is read as the plain string it already is.
    """
    if isinstance(value, Enum):
        candidates: tuple[Any, ...] = (value.value, value.name)
    else:
        candidates = (value,)
    return frozenset(text for item in candidates if (text := str(item or "").strip().lower()))


def is_destructive_operation(value: Any) -> bool:
    """Whether `value` reaches `FileOperationType.DELETE`, in either the raw or the validated shape.

    The one question the security layer keeps asking about a file tool's `operation`, asked of the alias
    map above rather than of a list written out beside it.
    """
    return bool(operation_spellings(value) & DELETE_OPERATION_SPELLINGS)


SOURCE_ARGUMENT_KEYS: tuple[str, ...] = ("source", "src", "target", "path", "file")
"""Every spelling `source` accepts, in the order the first of them wins.

Named because the security layer has to read the same one, and kept its own shorter list for a while:
the model validator reached `target`, `path` and `file`, while a permission check that only knew
`source` and `src` read nothing at all out of `{"target": "C:\\Users"}` and treated a call aimed at a
whole user profile as one that had not named a source. A list the two halves do not share is a list
that will disagree about where the source is.
"""


class FileOperationStatus(str, Enum):
    """Status of a controlled file operation execution."""

    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CANCELLED = "CANCELLED"
    DRY_RUN = "DRY_RUN"


class FileOperationArgs(BaseModel):
    """Schema for system.file_operations tool arguments."""

    operation: FileOperationType = Field(
        ...,
        description="Operation to perform: 'rename', 'copy', 'move', or 'delete'",
    )
    source: str = Field(
        ...,
        min_length=1,
        description="Source path or filename to operate on (e.g. 'Downloads/report.txt' or absolute path)",
    )
    destination: str | None = Field(
        default=None,
        description="Destination path, new name, or folder (required for rename, copy, move; omitted for delete)",
    )
    force: bool = Field(
        default=False,
        description="Raw request intent to overwrite existing destination (does NOT authorize overwrite without backend confirmation)",
    )
    overwrite_authorized: bool = Field(
        default=False,
        description="Internal backend authorization flag set after confirmation approval",
    )
    dry_run: bool = Field(
        default=False,
        description="If True, returns planned operation and validates preconditions without mutating disk",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional tracking and context metadata",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Normalize operation names, aliases, and input paths."""
        if not isinstance(data, dict):
            return data

        # 1. Normalize operation aliases
        op_val = data.get("operation") or data.get("action") or data.get("op")
        if isinstance(op_val, str):
            clean_op = op_val.strip().lower()
            data["operation"] = OPERATION_ALIASES.get(clean_op, clean_op)


        # 2. Normalize source aliases
        # `or`-chain semantics kept exactly: the first key with a value that is not empty, falsy or
        # None wins, and a non-string winner is left alone so the validation error names it.
        src_val = next((data[key] for key in SOURCE_ARGUMENT_KEYS if data.get(key)), None)
        if isinstance(src_val, str):
            data["source"] = src_val.strip()

        # 3. Normalize destination aliases
        dst_val = (
            data.get("destination")
            or data.get("dst")
            or data.get("dest")
            or data.get("target_path")
            or data.get("new_name")
            or data.get("to")
        )
        if isinstance(dst_val, str):
            data["destination"] = dst_val.strip()

        return data


class FileOperationResultData(BaseModel):
    """Structured response payload returned by system.file_operations tool."""

    operation: str = Field(..., description="Executed operation: 'rename', 'copy', 'move', 'delete'")
    source: str = Field(..., description="Absolute canonical source path before operation")
    destination: str | None = Field(default=None, description="Absolute canonical destination path after operation")
    source_exists_before: bool = Field(default=True, description="Whether source path existed before operation")
    source_exists_after: bool = Field(default=False, description="Whether source path exists after operation")
    destination_exists_after: bool | None = Field(
        default=None, description="Whether destination path exists after operation"
    )
    overwritten: bool = Field(default=False, description="Whether an existing destination file was overwritten")
    is_directory: bool = Field(default=False, description="Whether the operated target was a directory")
    size_bytes: int | None = Field(default=None, description="File size in bytes (None for directories)")
    status: str = Field(default=FileOperationStatus.COMPLETED.value, description="Execution status")
    verified: bool = Field(default=True, description="Whether final post-condition was verified on disk")
    message: str = Field(..., description="Human-readable summary of the operation outcome")
    error_code: str | None = Field(default=None, description="Structured machine-readable error code if failed")
    evidence: str | None = Field(default=None, description="Verification evidence string")
    execution_time_ms: float = Field(default=0.0, description="Elapsed execution time in milliseconds")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional tracking metadata")

