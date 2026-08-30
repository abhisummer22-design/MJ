"""Structured error hierarchy for Controlled File Operations (Phase 2.12)."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class FileOperationError(SystemToolError):
    """Base exception for all file operation failures."""

    def __init__(
        self,
        message: str,
        error_code: SystemToolErrorCode = SystemToolErrorCode.OPERATION_FAILED,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            message=message,
            error_code=error_code,
            retryable=kwargs.get("retryable", False),
            user_action_required=kwargs.get("user_action_required", False),
            tool_name=kwargs.get("tool_name", "system.file_operations"),
        )


class SourceNotFoundError(FileOperationError):
    """Raised when the specified source path does not exist on disk."""

    def __init__(self, source_path: str, message: str | None = None) -> None:
        msg = message or f"Source path '{source_path}' does not exist on disk."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.source_path = source_path


class DestinationAlreadyExistsError(FileOperationError):
    """Raised when destination path already exists and overwrite is prohibited."""

    def __init__(self, destination_path: str, message: str | None = None) -> None:
        msg = message or f"Destination path '{destination_path}' already exists. Overwrite is not permitted."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.destination_path = destination_path


class SourceAndDestinationSameError(FileOperationError):
    """Raised when source and destination point to the exact same filesystem object."""

    def __init__(self, path: str, message: str | None = None) -> None:
        msg = message or f"Source and destination point to the exact same path: '{path}'."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.path = path


class DestinationParentNotFoundError(FileOperationError):
    """Raised when destination's parent directory does not exist."""

    def __init__(self, parent_path: str, message: str | None = None) -> None:
        msg = message or f"Destination parent directory '{parent_path}' does not exist."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.parent_path = parent_path


class DirectoryNotEmptyError(FileOperationError):
    """Raised when attempting to delete a non-empty directory."""

    def __init__(self, directory_path: str, message: str | None = None) -> None:
        msg = message or f"Directory '{directory_path}' is not empty. Recursive deletion is forbidden."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.directory_path = directory_path


class ProtectedPathError(FileOperationError):
    """Raised when attempting to mutate or delete a system-critical or protected path."""

    def __init__(self, path: str, message: str | None = None) -> None:
        msg = message or f"Path '{path}' is a protected system directory/file and cannot be modified or deleted."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.PERMISSION_DENIED,
            user_action_required=False,
        )
        self.path = path


class PathTraversalError(FileOperationError):
    """Raised when directory traversal ('..') or illegal escape sequence is detected."""

    def __init__(self, path: str, message: str | None = None) -> None:
        msg = message or f"Path traversal ('..') or relative path escape detected in '{path}'."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.path = path


class InvalidPathError(FileOperationError):
    """Raised when path contains forbidden shell characters or malformed tokens."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(
            message=f"Invalid path '{path}': {reason}",
            error_code=SystemToolErrorCode.INVALID_INPUT,
            user_action_required=True,
        )
        self.path = path


class FileAccessDeniedError(FileOperationError):
    """Raised when operating system denies permission or file is read-only / locked."""

    def __init__(self, path: str, message: str | None = None) -> None:
        msg = message or f"Access denied by OS when accessing '{path}' (read-only, locked, or insufficient privileges)."
        super().__init__(
            message=msg,
            error_code=SystemToolErrorCode.PERMISSION_DENIED,
            user_action_required=True,
        )
        self.path = path


class FileOperationVerificationFailedError(FileOperationError):
    """Raised when post-operation filesystem verification fails."""

    def __init__(self, operation: str, details: str) -> None:
        super().__init__(
            message=f"Post-condition verification failed for file operation '{operation}': {details}",
            error_code=SystemToolErrorCode.VERIFICATION_FAILED,
            retryable=False,
            user_action_required=False,
        )


class FileOperationTimeoutError(FileOperationError):
    """Raised when a filesystem operation exceeds allocated timeout."""

    def __init__(self, operation: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"File operation '{operation}' timed out after {timeout_seconds}s.",
            error_code=SystemToolErrorCode.OPERATION_TIMEOUT,
            retryable=False,
            user_action_required=False,
        )
