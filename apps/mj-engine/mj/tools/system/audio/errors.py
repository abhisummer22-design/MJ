"""Structured exception hierarchy and error codes for Windows Volume Control."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class AudioErrorCode:
    """Specific error codes for Windows Master Volume Control."""

    AUDIO_DEVICE_UNAVAILABLE = "AUDIO_DEVICE_UNAVAILABLE"
    VOLUME_OPERATION_FAILED = "VOLUME_OPERATION_FAILED"
    VOLUME_VALUE_INVALID = "VOLUME_VALUE_INVALID"
    VOLUME_READ_FAILED = "VOLUME_READ_FAILED"
    VOLUME_SET_FAILED = "VOLUME_SET_FAILED"
    VOLUME_VERIFICATION_FAILED = "VOLUME_VERIFICATION_FAILED"
    VOLUME_OPERATION_TIMEOUT = "VOLUME_OPERATION_TIMEOUT"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"


class AudioError(SystemToolError):
    """Base exception for all system audio operations."""

    def __init__(
        self,
        message: str,
        error_code: str = AudioErrorCode.VOLUME_OPERATION_FAILED,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str = "system.volume_control",
        action: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=retryable,
            user_action_required=user_action_required,
            tool_name=tool_name,
        )
        self.audio_error_code = error_code
        self.action = action

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        base["error_code"] = self.audio_error_code
        if self.action:
            base["action"] = self.action
        return base


class AudioDeviceUnavailableError(AudioError):
    """Raised when no active audio output device or endpoint is detected."""

    def __init__(self, reason: str = "No default audio endpoint or playback device found.") -> None:
        super().__init__(
            message=f"Audio device unavailable: {reason}",
            error_code=AudioErrorCode.AUDIO_DEVICE_UNAVAILABLE,
            user_action_required=True,
        )


class VolumeValueInvalidError(AudioError):
    """Raised when the requested volume percentage or delta is outside the valid 0-100 range."""

    def __init__(self, value: Any, reason: str = "Volume must be a number between 0 and 100.") -> None:
        super().__init__(
            message=f"Invalid volume value '{value}': {reason}",
            error_code=AudioErrorCode.VOLUME_VALUE_INVALID,
            user_action_required=True,
        )


class VolumeReadFailedError(AudioError):
    """Raised when querying the current master volume level fails."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Failed to read master volume state: {reason}",
            error_code=AudioErrorCode.VOLUME_READ_FAILED,
            retryable=True,
        )


class VolumeSetFailedError(AudioError):
    """Raised when mutating master volume level fails."""

    def __init__(self, target_volume: float, reason: str) -> None:
        super().__init__(
            message=f"Failed to set master volume to {target_volume}%: {reason}",
            error_code=AudioErrorCode.VOLUME_SET_FAILED,
            retryable=True,
        )


class VolumeVerificationFailedError(AudioError):
    """Raised when post-operation volume observation does not match requested target."""

    def __init__(self, expected: Any, actual: Any, reason: str | None = None) -> None:
        msg = f"Volume verification failed: expected {expected}, observed {actual}."
        if reason:
            msg += f" ({reason})"
        super().__init__(
            message=msg,
            error_code=AudioErrorCode.VOLUME_VERIFICATION_FAILED,
            retryable=True,
        )


class VolumeOperationTimeoutError(AudioError):
    """Raised when audio API operation exceeds timeout threshold."""

    def __init__(self, action: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Volume operation '{action}' timed out after {timeout_seconds:.1f}s.",
            error_code=AudioErrorCode.VOLUME_OPERATION_TIMEOUT,
            retryable=True,
            action=action,
        )
