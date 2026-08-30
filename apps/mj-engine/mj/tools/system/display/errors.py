"""Structured exceptions and error codes for Windows Display Brightness Control."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class BrightnessErrorCode:
    """Specific error codes for display brightness control."""

    BRIGHTNESS_NOT_SUPPORTED = "BRIGHTNESS_NOT_SUPPORTED"
    BRIGHTNESS_DEVICE_UNAVAILABLE = "BRIGHTNESS_DEVICE_UNAVAILABLE"
    BRIGHTNESS_VALUE_INVALID = "BRIGHTNESS_VALUE_INVALID"
    BRIGHTNESS_READ_FAILED = "BRIGHTNESS_READ_FAILED"
    BRIGHTNESS_SET_FAILED = "BRIGHTNESS_SET_FAILED"
    BRIGHTNESS_VERIFICATION_FAILED = "BRIGHTNESS_VERIFICATION_FAILED"
    BRIGHTNESS_OPERATION_TIMEOUT = "BRIGHTNESS_OPERATION_TIMEOUT"
    MULTI_MONITOR_BRIGHTNESS_NOT_SUPPORTED = "MULTI_MONITOR_BRIGHTNESS_NOT_SUPPORTED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"


class DisplayBrightnessError(SystemToolError):
    """Base exception for display brightness operations."""

    def __init__(
        self,
        message: str,
        error_code: str = BrightnessErrorCode.BRIGHTNESS_NOT_SUPPORTED,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str = "system.brightness_control",
        action: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=retryable,
            user_action_required=user_action_required,
            tool_name=tool_name,
        )
        self.brightness_error_code = error_code
        self.action = action

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        base["error_code"] = self.brightness_error_code
        if self.action:
            base["action"] = self.action
        return base


class BrightnessNotSupportedError(DisplayBrightnessError):
    """Raised when the active monitor/display or driver does not support software brightness control."""

    def __init__(self, reason: str = "Display hardware does not support software brightness control.") -> None:
        super().__init__(
            message=f"Brightness control not supported: {reason}",
            error_code=BrightnessErrorCode.BRIGHTNESS_NOT_SUPPORTED,
            user_action_required=False,
        )


class BrightnessDeviceUnavailableError(DisplayBrightnessError):
    """Raised when no active physical monitor endpoint is detected."""

    def __init__(self, reason: str = "No active physical monitor detected.") -> None:
        super().__init__(
            message=f"Display device unavailable: {reason}",
            error_code=BrightnessErrorCode.BRIGHTNESS_DEVICE_UNAVAILABLE,
            user_action_required=True,
        )


class BrightnessValueInvalidError(DisplayBrightnessError):
    """Raised when requested brightness value is outside [0 - 100]."""

    def __init__(self, value: Any, reason: str = "Brightness must be a number between 0 and 100.") -> None:
        super().__init__(
            message=f"Invalid brightness value '{value}': {reason}",
            error_code=BrightnessErrorCode.BRIGHTNESS_VALUE_INVALID,
            user_action_required=True,
        )


class BrightnessReadFailedError(DisplayBrightnessError):
    """Raised when reading current display brightness level fails."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Failed to read display brightness: {reason}",
            error_code=BrightnessErrorCode.BRIGHTNESS_READ_FAILED,
            retryable=True,
        )


class BrightnessSetFailedError(DisplayBrightnessError):
    """Raised when setting display brightness level fails."""

    def __init__(self, target_brightness: float, reason: str) -> None:
        super().__init__(
            message=f"Failed to set display brightness to {target_brightness}%: {reason}",
            error_code=BrightnessErrorCode.BRIGHTNESS_SET_FAILED,
            retryable=True,
        )


class BrightnessVerificationFailedError(DisplayBrightnessError):
    """Raised when post-operation brightness observation does not match requested target."""

    def __init__(self, expected: Any, actual: Any, reason: str | None = None) -> None:
        msg = f"Brightness verification failed: expected {expected}, observed {actual}."
        if reason:
            msg += f" ({reason})"
        super().__init__(
            message=msg,
            error_code=BrightnessErrorCode.BRIGHTNESS_VERIFICATION_FAILED,
            retryable=True,
        )


class BrightnessOperationTimeoutError(DisplayBrightnessError):
    """Raised when display brightness operation exceeds timeout threshold."""

    def __init__(self, action: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Brightness operation '{action}' timed out after {timeout_seconds:.1f}s.",
            error_code=BrightnessErrorCode.BRIGHTNESS_OPERATION_TIMEOUT,
            retryable=True,
            action=action,
        )


class MultiMonitorBrightnessNotSupportedError(DisplayBrightnessError):
    """Raised when multi-monitor concurrent brightness management is requested beyond single primary display."""

    def __init__(self, monitor_count: int) -> None:
        super().__init__(
            message=f"Multi-monitor brightness control not supported ({monitor_count} monitors detected). Primary display only.",
            error_code=BrightnessErrorCode.MULTI_MONITOR_BRIGHTNESS_NOT_SUPPORTED,
            user_action_required=False,
        )
