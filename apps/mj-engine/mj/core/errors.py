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


# AI Provider specific exceptions
class AIException(MJEngineException):
    """Base exception for AI provider integration."""

    def __init__(
        self,
        code: str = "AI_ERROR",
        message: str = "AI provider encountered an error",
        status_code: int = 502,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, extra=extra)


class AIAuthException(AIException):
    """Exception for AI provider authentication failures (401/403)."""

    def __init__(self, message: str = "AI provider authentication failed", extra: dict[str, Any] | None = None) -> None:
        super().__init__(code="AI_AUTH_FAILED", message=message, status_code=401, extra=extra)


class AITimeoutException(AIException):
    """Exception for AI provider request timeouts."""

    def __init__(self, message: str = "AI provider request timed out", extra: dict[str, Any] | None = None) -> None:
        super().__init__(code="AI_TIMEOUT", message=message, status_code=504, extra=extra)


class AIEndpointUnreachableException(AIException):
    """Exception when AI endpoint or Tailscale route is unreachable."""

    def __init__(
        self,
        message: str = "AI endpoint is unreachable. Verify network or Tailscale connection.",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code="AI_ENDPOINT_UNREACHABLE", message=message, status_code=503, extra=extra)


class AIInvalidResponseException(AIException):
    """Exception when AI provider returns malformed or unexpected response format."""

    def __init__(
        self,
        message: str = "AI provider returned an invalid response schema",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code="AI_INVALID_RESPONSE", message=message, status_code=502, extra=extra)


class AIServerErrorException(AIException):
    """Exception when AI provider returns 5xx server error."""

    def __init__(
        self,
        message: str = "AI provider server encountered an internal error",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code="AI_SERVER_ERROR", message=message, status_code=502, extra=extra)


class AIRequestException(AIException):
    """Exception when AI provider rejects request parameters (400/422)."""

    def __init__(
        self,
        message: str = "AI provider rejected the request parameters",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code="AI_REQUEST_FAILED", message=message, status_code=400, extra=extra)


class AIToolsUnsupportedException(AIRequestException):
    """Exception when the AI endpoint or model cannot do function calling.

    A subclass of AIRequestException so a caller that does not care why a request was refused still
    handles it; a caller that offers tools as an optional extra can catch this one and carry on without.
    """

    def __init__(
        self,
        message: str = "This AI model does not support tool calling",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message=message, extra=extra)
        self.code = "AI_TOOLS_UNSUPPORTED"


class AIConfigException(AIException):
    """Exception when AI provider configuration is missing or invalid."""

    def __init__(
        self,
        message: str = "AI provider is not configured. Set AI_BASE_URL and AI_MODEL.",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code="AI_CONFIG_ERROR", message=message, status_code=503, extra=extra)
