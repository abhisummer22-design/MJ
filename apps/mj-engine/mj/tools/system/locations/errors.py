"""Structured exception hierarchy and error codes for Location and File Explorer Navigation."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class LocationErrorCode:
    """Specific error codes for Windows File Explorer and location navigation."""

    LOCATION_NOT_FOUND = "LOCATION_NOT_FOUND"
    INVALID_LOCATION = "INVALID_LOCATION"
    DRIVE_NOT_FOUND = "DRIVE_NOT_FOUND"
    DRIVE_NOT_ACCESSIBLE = "DRIVE_NOT_ACCESSIBLE"
    KNOWN_FOLDER_UNAVAILABLE = "KNOWN_FOLDER_UNAVAILABLE"
    FILE_EXPLORER_OPEN_FAILED = "FILE_EXPLORER_OPEN_FAILED"
    FILE_EXPLORER_TIMEOUT = "FILE_EXPLORER_TIMEOUT"
    LOCATION_VERIFICATION_FAILED = "LOCATION_VERIFICATION_FAILED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"


class LocationError(SystemToolError):
    """Base exception for all system location and file explorer operations."""

    def __init__(
        self,
        message: str,
        error_code: str = LocationErrorCode.FILE_EXPLORER_OPEN_FAILED,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str = "system.open_system_location",
        location_target: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=retryable,
            user_action_required=user_action_required,
            tool_name=tool_name,
        )
        self.location_error_code = error_code
        self.location_target = location_target

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        base["error_code"] = self.location_error_code
        if self.location_target:
            base["location_target"] = self.location_target
        return base


class LocationNotFoundError(LocationError):
    """Raised when the specified target path or folder name does not exist on disk."""

    def __init__(self, target: str, reason: str | None = None) -> None:
        msg = f"System location '{target}' was not found on the local filesystem."
        if reason:
            msg += f" ({reason})"
        super().__init__(
            message=msg,
            error_code=LocationErrorCode.LOCATION_NOT_FOUND,
            user_action_required=True,
            location_target=target,
        )


class DriveNotFoundError(LocationError):
    """Raised when the requested drive letter does not exist on the Windows host."""

    def __init__(self, drive_letter: str) -> None:
        import re

        match = re.search(r"\b([a-zA-Z])\b", drive_letter)
        letter = match.group(1).upper() if match else drive_letter.upper().rstrip(":")
        drive_str = f"{letter}:"
        super().__init__(
            message=f"Drive '{drive_str}' does not exist on this Windows host.",
            error_code=LocationErrorCode.DRIVE_NOT_FOUND,
            user_action_required=True,
            location_target=drive_str,
        )


class DriveNotAccessibleError(LocationError):
    """Raised when the drive exists but cannot be read or opened."""

    def __init__(self, drive_letter: str, reason: str | None = None) -> None:
        drive_str = f"{drive_letter.upper().rstrip(':')}:"
        msg = f"Drive '{drive_str}' is not accessible."
        if reason:
            msg += f" ({reason})"
        super().__init__(
            message=msg,
            error_code=LocationErrorCode.DRIVE_NOT_ACCESSIBLE,
            user_action_required=True,
            location_target=drive_str,
        )


class KnownFolderUnavailableError(LocationError):
    """Raised when a standard Windows known folder (e.g. Downloads, Documents) is missing."""

    def __init__(self, folder_name: str, resolved_path: str | None = None) -> None:
        msg = f"Known folder '{folder_name}' is unavailable or not configured."
        if resolved_path:
            msg += f" (Resolved path '{resolved_path}' does not exist)"
        super().__init__(
            message=msg,
            error_code=LocationErrorCode.KNOWN_FOLDER_UNAVAILABLE,
            user_action_required=True,
            location_target=folder_name,
        )


class InvalidLocationError(LocationError):
    """Raised when the input contains forbidden characters, malicious patterns, or invalid syntax."""

    def __init__(self, target: str, reason: str = "Invalid syntax or contains forbidden characters.") -> None:
        super().__init__(
            message=f"Invalid location target '{target}': {reason}",
            error_code=LocationErrorCode.INVALID_LOCATION,
            user_action_required=True,
            location_target=target,
        )


class FileExplorerOpenFailedError(LocationError):
    """Raised when the underlying Windows process fails to spawn or execute."""

    def __init__(self, target: str, reason: str) -> None:
        super().__init__(
            message=f"Failed to open File Explorer for '{target}': {reason}",
            error_code=LocationErrorCode.FILE_EXPLORER_OPEN_FAILED,
            retryable=True,
            location_target=target,
        )


class FileExplorerTimeoutError(LocationError):
    """Raised when opening File Explorer exceeds configured timeout boundary."""

    def __init__(self, target: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Timed out opening File Explorer for '{target}' after {timeout_seconds:.1f}s.",
            error_code=LocationErrorCode.FILE_EXPLORER_TIMEOUT,
            retryable=True,
            location_target=target,
        )


class LocationVerificationFailedError(LocationError):
    """Raised when post-launch observation fails to verify Explorer is running."""

    def __init__(self, target: str, reason: str | None = None) -> None:
        msg = f"Verification failed for location '{target}'."
        if reason:
            msg += f" Reason: {reason}"
        super().__init__(
            message=msg,
            error_code=LocationErrorCode.LOCATION_VERIFICATION_FAILED,
            retryable=True,
            location_target=target,
        )
