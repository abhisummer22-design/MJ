"""Structured error taxonomy for Windows Task Manager & System Overview (Phase 2.10)."""

from enum import Enum
from typing import Any


class SystemOverviewErrorCode(str, Enum):
    """Machine-readable error codes for system overview operations."""

    SYSTEM_OVERVIEW_FAILED = "SYSTEM_OVERVIEW_FAILED"
    CPU_METRIC_UNAVAILABLE = "CPU_METRIC_UNAVAILABLE"
    MEMORY_METRIC_UNAVAILABLE = "MEMORY_METRIC_UNAVAILABLE"
    DISK_METRIC_UNAVAILABLE = "DISK_METRIC_UNAVAILABLE"
    HEALTH_CLASSIFICATION_FAILED = "HEALTH_CLASSIFICATION_FAILED"
    SYSTEM_OVERVIEW_TIMEOUT = "SYSTEM_OVERVIEW_TIMEOUT"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


class SystemOverviewError(Exception):
    """Base exception for system overview operations."""

    def __init__(
        self,
        message: str,
        error_code: SystemOverviewErrorCode = SystemOverviewErrorCode.SYSTEM_OVERVIEW_FAILED,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.retryable = retryable

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code.value,
            "message": self.message,
            "retryable": self.retryable,
        }


class CpuMetricUnavailableError(SystemOverviewError):
    """Raised when CPU metrics cannot be collected."""

    def __init__(self, message: str = "Host CPU metrics unavailable", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemOverviewErrorCode.CPU_METRIC_UNAVAILABLE,
            retryable=kwargs.get("retryable", False),
        )


class MemoryMetricUnavailableError(SystemOverviewError):
    """Raised when Memory metrics cannot be collected."""

    def __init__(self, message: str = "Host memory metrics unavailable", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemOverviewErrorCode.MEMORY_METRIC_UNAVAILABLE,
            retryable=kwargs.get("retryable", False),
        )


class SystemOverviewTimeoutError(SystemOverviewError):
    """Raised when system overview collection times out."""

    def __init__(self, message: str = "System overview collection timed out", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            error_code=SystemOverviewErrorCode.SYSTEM_OVERVIEW_TIMEOUT,
            retryable=True,
        )
