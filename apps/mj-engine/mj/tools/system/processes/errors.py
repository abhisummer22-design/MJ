"""Structured error taxonomy for Windows Process Monitoring."""

from enum import Enum
from typing import Any


class ProcessErrorCode(str, Enum):
    """Machine-readable error codes for process monitoring operations."""

    PROCESS_ENUMERATION_FAILED = "PROCESS_ENUMERATION_FAILED"
    PROCESS_ACCESS_DENIED = "PROCESS_ACCESS_DENIED"
    PROCESS_INFORMATION_UNAVAILABLE = "PROCESS_INFORMATION_UNAVAILABLE"
    PROCESS_DISAPPEARED = "PROCESS_DISAPPEARED"
    PROCESS_QUERY_INVALID = "PROCESS_QUERY_INVALID"
    PROCESS_LIMIT_INVALID = "PROCESS_LIMIT_INVALID"
    PROCESS_MONITOR_TIMEOUT = "PROCESS_MONITOR_TIMEOUT"
    PROCESS_VERIFICATION_FAILED = "PROCESS_VERIFICATION_FAILED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    PERMISSION_DENIED = "PERMISSION_DENIED"


class ProcessError(Exception):
    """Base exception for all process monitoring errors."""

    def __init__(
        self,
        message: str,
        error_code: ProcessErrorCode = ProcessErrorCode.PROCESS_ENUMERATION_FAILED,
        retryable: bool = False,
        user_action_required: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.retryable = retryable
        self.user_action_required = user_action_required

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code.value,
            "message": self.message,
            "retryable": self.retryable,
            "user_action_required": self.user_action_required,
        }


class ProcessEnumerationFailedError(ProcessError):
    """Raised when host process table cannot be queried."""

    def __init__(self, message: str = "Failed to enumerate running processes", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_ENUMERATION_FAILED,
            retryable=kwargs.get("retryable", True),
        )


class ProcessAccessDeniedError(ProcessError):
    """Raised when insufficient privileges prevent inspecting a process."""

    def __init__(self, message: str = "Access denied when inspecting process", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_ACCESS_DENIED,
            retryable=False,
            user_action_required=False,
        )


class ProcessInformationUnavailableError(ProcessError):
    """Raised when required process metrics cannot be collected."""

    def __init__(self, message: str = "Process information unavailable", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_INFORMATION_UNAVAILABLE,
            retryable=kwargs.get("retryable", False),
        )


class ProcessDisappearedError(ProcessError):
    """Raised when a process terminates during observation."""

    def __init__(self, pid: int, **kwargs: Any) -> None:
        super().__init__(
            message=f"Process with PID {pid} disappeared during observation",
            error_code=ProcessErrorCode.PROCESS_DISAPPEARED,
            retryable=False,
        )
        self.pid = pid


class ProcessQueryInvalidError(ProcessError):
    """Raised when search query or filter arguments are invalid."""

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_QUERY_INVALID,
            retryable=False,
        )


class ProcessLimitInvalidError(ProcessError):
    """Raised when result limit is out of acceptable bounds."""

    def __init__(self, message: str = "Process limit must be between 1 and 100", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_LIMIT_INVALID,
            retryable=False,
        )


class ProcessMonitorTimeoutError(ProcessError):
    """Raised when process monitoring operation exceeds its allotted timeout."""

    def __init__(self, message: str = "Process monitoring operation timed out", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_MONITOR_TIMEOUT,
            retryable=True,
        )


class ProcessVerificationFailedError(ProcessError):
    """Raised when post-observation verification fails."""

    def __init__(self, message: str = "Process result verification failed", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ProcessErrorCode.PROCESS_VERIFICATION_FAILED,
            retryable=True,
        )
