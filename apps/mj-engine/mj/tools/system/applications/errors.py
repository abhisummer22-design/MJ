"""Specific exception hierarchy and error codes for Application Discovery & Launch."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class ApplicationErrorCode:
    """Error codes specific to application resolution and execution."""

    APPLICATION_NOT_FOUND = "APPLICATION_NOT_FOUND"
    APPLICATION_AMBIGUOUS = "APPLICATION_AMBIGUOUS"
    APPLICATION_TARGET_INVALID = "APPLICATION_TARGET_INVALID"
    APPLICATION_PATH_NOT_FOUND = "APPLICATION_PATH_NOT_FOUND"
    APPLICATION_LAUNCH_FAILED = "APPLICATION_LAUNCH_FAILED"
    APPLICATION_LAUNCH_TIMEOUT = "APPLICATION_LAUNCH_TIMEOUT"
    APPLICATION_PROCESS_NOT_DETECTED = "APPLICATION_PROCESS_NOT_DETECTED"
    APPLICATION_PERMISSION_DENIED = "APPLICATION_PERMISSION_DENIED"
    APPLICATION_ALREADY_RUNNING = "APPLICATION_ALREADY_RUNNING"
    APPLICATION_VERIFICATION_FAILED = "APPLICATION_VERIFICATION_FAILED"


class ApplicationLaunchError(SystemToolError):
    """Base exception for application discovery, resolution, and launch failures."""

    def __init__(
        self,
        message: str,
        error_code: str = ApplicationErrorCode.APPLICATION_LAUNCH_FAILED,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str = "system.open_application",
        candidates: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=retryable,
            user_action_required=user_action_required,
            tool_name=tool_name,
        )
        self.app_error_code = error_code
        self.candidates = candidates or []

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        base["error_code"] = self.app_error_code
        if self.candidates:
            base["candidates"] = self.candidates
        return base


class ApplicationNotFoundError(ApplicationLaunchError):
    """Raised when no matching application could be resolved."""

    def __init__(self, query: str) -> None:
        super().__init__(
            message=f"Application matching query '{query}' was not found on this system.",
            error_code=ApplicationErrorCode.APPLICATION_NOT_FOUND,
            retryable=False,
            user_action_required=True,
        )


class ApplicationAmbiguousError(ApplicationLaunchError):
    """Raised when multiple candidate applications match a query with similar confidence."""

    def __init__(self, query: str, candidate_names: list[str]) -> None:
        super().__init__(
            message=f"Application query '{query}' is ambiguous between: {', '.join(candidate_names)}.",
            error_code=ApplicationErrorCode.APPLICATION_AMBIGUOUS,
            retryable=False,
            user_action_required=True,
            candidates=[{"name": name} for name in candidate_names],
        )


class ApplicationTargetInvalidError(ApplicationLaunchError):
    """Raised when the requested application target is corrupted, malicious, or malformed."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message=message,
            error_code=ApplicationErrorCode.APPLICATION_TARGET_INVALID,
            retryable=False,
            user_action_required=False,
        )


class ApplicationPathNotFoundError(ApplicationLaunchError):
    """Raised when the resolved executable path does not exist on disk."""

    def __init__(self, executable_path: str, app_name: str) -> None:
        super().__init__(
            message=f"Executable path for '{app_name}' does not exist: '{executable_path}'.",
            error_code=ApplicationErrorCode.APPLICATION_PATH_NOT_FOUND,
            retryable=False,
            user_action_required=True,
        )


class ApplicationProcessNotDetectedError(ApplicationLaunchError):
    """Raised when the launched application process could not be observed."""

    def __init__(self, app_name: str) -> None:
        super().__init__(
            message=f"Application process for '{app_name}' was not detected after launch.",
            error_code=ApplicationErrorCode.APPLICATION_PROCESS_NOT_DETECTED,
            retryable=True,
            user_action_required=False,
        )


class ApplicationLaunchTimeoutError(ApplicationLaunchError):
    """Raised when application launch or verification exceeded timeout budget."""

    def __init__(self, app_name: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Launch of '{app_name}' timed out after {timeout_seconds:.1f}s.",
            error_code=ApplicationErrorCode.APPLICATION_LAUNCH_TIMEOUT,
            retryable=True,
            user_action_required=False,
        )


class ApplicationVerificationFailedError(ApplicationLaunchError):
    """Raised when post-launch verification fails."""

    def __init__(self, app_name: str, reason: str) -> None:
        super().__init__(
            message=f"Verification failed for '{app_name}': {reason}",
            error_code=ApplicationErrorCode.APPLICATION_VERIFICATION_FAILED,
            retryable=True,
            user_action_required=False,
        )


class ApplicationLaunchFailedError(ApplicationLaunchError):
    """Raised when application launch execution fails."""

    def __init__(self, message: str, **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=ApplicationErrorCode.APPLICATION_LAUNCH_FAILED,
            retryable=kwargs.get("retryable", False),
            user_action_required=kwargs.get("user_action_required", False),
        )
