from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class WindowError(SystemToolError):
    """Base exception for window management operations."""

    def __init__(self, message: str, code: str = "WINDOW_ERROR") -> None:
        super().__init__(message=message, error_code=SystemToolErrorCode.OPERATION_FAILED)
        self.code = code


class WindowNotFoundError(WindowError):
    """Raised when no desktop window matching the target criteria could be found."""

    def __init__(self, target: str | int | None) -> None:
        super().__init__(
            message=f"No matching window found for target '{target}'.",
            code="WINDOW_NOT_FOUND",
        )
        self.target = target


class AmbiguousWindowTargetError(WindowError):
    """Raised when target matching resolved to multiple distinct windows and cannot disambiguate safely."""

    def __init__(self, target: str | int | None, candidates: list[str]) -> None:
        candidates_str = ", ".join(f"'{c}'" for c in candidates[:5])
        super().__init__(
            message=f"Multiple windows matched target '{target}' ({candidates_str}). Specify a more precise title or HWND.",
            code="AMBIGUOUS_WINDOW_TARGET",
        )
        self.target = target
        self.candidates = candidates


class WindowAccessDeniedError(WindowError):
    """Raised when attempting to operate on protected Windows system windows or elevated windows."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="WINDOW_ACCESS_DENIED")


class InvalidWindowCoordinatesError(WindowError):
    """Raised when invalid or out-of-bounds coordinates/dimensions are requested."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="INVALID_WINDOW_COORDINATES")


class WindowOperationFailedError(WindowError):
    """Raised when native Win32 window operation API call fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="WINDOW_OPERATION_FAILED")


class WindowVerificationFailedError(WindowError):
    """Raised when post-operation window state verification failed."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="WINDOW_VERIFICATION_FAILED")


class WindowStateVerificationFailedError(WindowVerificationFailedError):
    """Raised when window state transition verification failed on host."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message)
        self.code = "WINDOW_STATE_VERIFICATION_FAILED"


class WindowFocusFailedError(WindowError):
    """Raised when operating system focus restrictions prevent activating target window."""

    def __init__(self, message: str = "Operating system focus restrictions prevented bringing window to foreground.") -> None:
        super().__init__(message=message, code="WINDOW_FOCUS_FAILED")


class WindowCloseIncompleteError(WindowError):
    """Raised when a window close request did not terminate or complete normally."""

    def __init__(self, message: str = "Window close request incomplete or blocked by application prompt.") -> None:
        super().__init__(message=message, code="WINDOW_CLOSE_INCOMPLETE")


class WindowOperationTimeoutError(WindowError):
    """Raised when window management operation exceeded bounded execution timeout."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message, code="WINDOW_TIMEOUT")


# Alias for AmbiguousWindowTargetError
WindowAmbiguousError = AmbiguousWindowTargetError
ApplicationAmbiguousError = AmbiguousWindowTargetError
