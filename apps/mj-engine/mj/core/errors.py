"""Centralized error handling models and exception definitions."""

from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error payload details."""

    code: str = Field(..., description="Machine-readable error code")
    message: str = Field(..., description="Human-readable error description")
    request_id: str | None = Field(default=None, description="Correlation request ID")


class ErrorResponse(BaseModel):
    """Standardized API error response format."""

    error: ErrorDetail


class MJEngineException(Exception):
    """Base application exception for MJ Engine."""

    def __init__(
        self,
        code: str = "INTERNAL_ERROR",
        message: str = "An unexpected error occurred in MJ Engine",
        status_code: int = 500,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


class InvalidRequestException(MJEngineException):
    """Exception for invalid client requests."""

    def __init__(self, message: str = "Request could not be processed", extra: dict[str, Any] | None = None) -> None:
        super().__init__(code="INVALID_REQUEST", message=message, status_code=400, extra=extra)


class ResourceNotFoundException(MJEngineException):
    """Exception for resources not found."""

    def __init__(self, message: str = "Requested resource not found", extra: dict[str, Any] | None = None) -> None:
        super().__init__(code="NOT_FOUND", message=message, status_code=404, extra=extra)
