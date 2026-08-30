"""Structured error hierarchy for the Windows System Tool Foundation."""

from enum import Enum
from typing import Any


class SystemToolErrorCode(str, Enum):
    """Machine-readable taxonomy of system tool error conditions."""

    SYSTEM_UNAVAILABLE = "SYSTEM_UNAVAILABLE"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    DEPENDENCY_MISSING = "DEPENDENCY_MISSING"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    INVALID_INPUT = "INVALID_INPUT"
    OPERATION_TIMEOUT = "OPERATION_TIMEOUT"
    OPERATION_FAILED = "OPERATION_FAILED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"


class SystemToolError(Exception):
    """Base exception for all system tool and adapter failures."""

    def __init__(
        self,
        message: str,
        error_code: SystemToolErrorCode = SystemToolErrorCode.OPERATION_FAILED,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.retryable = retryable
        self.user_action_required = user_action_required
        self.tool_name = tool_name

    def to_dict(self) -> dict[str, Any]:
        """Serialize error details for logs and structured API error responses."""
        return {
            "error_code": self.error_code.value,
            "message": self.message,
            "retryable": self.retryable,
            "user_action_required": self.user_action_required,
            "tool_name": self.tool_name,
        }


class SystemUnavailableError(SystemToolError):
    """Raised when the underlying operating system subsystem is unavailable."""

    def __init__(self, message: str = "System tool subsystem is currently unavailable", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.SYSTEM_UNAVAILABLE,
            retryable=kwargs.get("retryable", False),
            user_action_required=kwargs.get("user_action_required", False),
            tool_name=kwargs.get("tool_name"),
        )


class UnsupportedPlatformError(SystemToolError):
    """Raised when an operation is executed on an unsupported operating system."""

    def __init__(self, platform_name: str, **kwargs: Any) -> None:
        super().__init__(
            message=f"Platform '{platform_name}' is not supported by this system adapter.",
            error_code=SystemToolErrorCode.UNSUPPORTED_PLATFORM,
            retryable=False,
            user_action_required=False,
            tool_name=kwargs.get("tool_name"),
        )


class DependencyMissingError(SystemToolError):
    """Raised when an action requires an optional package that is missing."""

    def __init__(self, dependency_name: str, **kwargs: Any) -> None:
        super().__init__(
            message=f"Required system dependency '{dependency_name}' is missing.",
            error_code=SystemToolErrorCode.DEPENDENCY_MISSING,
            retryable=False,
            user_action_required=True,
            tool_name=kwargs.get("tool_name"),
        )


class SystemPermissionDeniedError(SystemToolError):
    """Raised when operating system or policy permission is denied."""

    def __init__(self, message: str = "Permission denied for system operation", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.PERMISSION_DENIED,
            retryable=False,
            user_action_required=True,
            tool_name=kwargs.get("tool_name"),
        )


class SystemInvalidInputError(SystemToolError):
    """Raised when tool arguments fail system validation or safety bounds."""

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.INVALID_INPUT,
            retryable=False,
            user_action_required=False,
            tool_name=kwargs.get("tool_name"),
        )


class SystemOperationTimeoutError(SystemToolError):
    """Raised when a system operation exceeds its allowed timeout budget."""

    def __init__(self, message: str = "System operation timed out", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_TIMEOUT,
            retryable=True,
            user_action_required=False,
            tool_name=kwargs.get("tool_name"),
        )


class SystemOperationFailedError(SystemToolError):
    """Raised when a system call or API returns an unexpected error."""

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=kwargs.get("retryable", False),
            user_action_required=kwargs.get("user_action_required", False),
            tool_name=kwargs.get("tool_name"),
        )


class SystemVerificationFailedError(SystemToolError):
    """Raised when post-condition observation does not match expected state."""

    def __init__(self, message: str = "System post-condition verification failed", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.VERIFICATION_FAILED,
            retryable=kwargs.get("retryable", True),
            user_action_required=False,
            tool_name=kwargs.get("tool_name"),
        )


class NotImplementedSystemError(SystemToolError):
    """Raised explicitly when a capability is registered but not yet implemented."""

    def __init__(self, feature_name: str, phase_target: str = "Phase 2", **kwargs: Any) -> None:
        super().__init__(
            message=f"System capability '{feature_name}' is not yet implemented (scheduled for {phase_target}).",
            error_code=SystemToolErrorCode.NOT_IMPLEMENTED,
            retryable=False,
            user_action_required=False,
            tool_name=kwargs.get("tool_name"),
        )
