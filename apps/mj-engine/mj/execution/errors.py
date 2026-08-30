"""Structured execution exceptions and domain error codes."""

from typing import Any


class ExecutionError(Exception):
    """Base exception for action orchestration and tool execution errors."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class ToolNotFoundError(ExecutionError):
    """Raised when the requested tool is not registered in ToolRegistry."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            code="TOOL_NOT_FOUND",
            message=f"Tool '{tool_name}' is not registered in the ToolRegistry.",
            details={"tool_name": tool_name},
        )


class ToolArgumentInvalidError(ExecutionError):
    """Raised when tool arguments fail schema validation or contain unsafe payloads."""

    def __init__(self, tool_name: str, message: str, errors: Any = None) -> None:
        super().__init__(
            code="TOOL_ARGUMENT_INVALID",
            message=f"Invalid arguments for tool '{tool_name}': {message}",
            details={"tool_name": tool_name, "errors": errors},
        )


class PermissionDeniedExecutionError(ExecutionError):
    """Raised when tool execution is attempted without valid ALLOW permission."""

    def __init__(self, tool_name: str, reason: str) -> None:
        super().__init__(
            code="PERMISSION_DENIED",
            message=f"Execution of tool '{tool_name}' is unauthorized: {reason}",
            details={"tool_name": tool_name, "reason": reason},
        )


class DuplicateExecutionError(ExecutionError):
    """Raised when a task step is already executing concurrently."""

    def __init__(self, task_id: str | None, step_id: str | None) -> None:
        super().__init__(
            code="DUPLICATE_EXECUTION",
            message=f"Task step '{task_id}:{step_id}' is already currently executing.",
            details={"task_id": task_id, "step_id": step_id},
        )


class ToolTimeoutError(ExecutionError):
    """Raised when tool execution exceeds its configured timeout deadline."""

    def __init__(self, tool_name: str, timeout_seconds: float) -> None:
        super().__init__(
            code="TOOL_TIMEOUT",
            message=f"Tool '{tool_name}' timed out after {timeout_seconds:.1f}s.",
            details={"tool_name": tool_name, "timeout_seconds": timeout_seconds},
        )


class ToolExecutionFailedError(ExecutionError):
    """Raised when the underlying tool raises an unhandled runtime error."""

    def __init__(self, tool_name: str, original_error: str) -> None:
        super().__init__(
            code="TOOL_EXECUTION_FAILED",
            message=f"Tool '{tool_name}' failed during execution: {original_error}",
            details={"tool_name": tool_name, "original_error": original_error},
        )


class ExecutionCancelledError(ExecutionError):
    """Raised when execution was cancelled while in progress."""

    def __init__(self, tool_name: str, reason: str = "Cancelled by user") -> None:
        super().__init__(
            code="EXECUTION_CANCELLED",
            message=f"Execution of tool '{tool_name}' was cancelled: {reason}",
            details={"tool_name": tool_name, "reason": reason},
        )
