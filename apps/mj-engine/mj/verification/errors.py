"""Exceptions for observation and verification subsystems."""

from typing import Any


class VerificationError(Exception):
    """Base exception for verification and observation failures."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ObservationError(VerificationError):
    """Raised when evidence observation fails or encounters permission issues."""


class StrategyNotFoundError(VerificationError):
    """Raised when no suitable verification strategy is registered for a tool."""


class VerificationTimeoutError(VerificationError):
    """Raised when verification polling exceeds maximum timeout without conclusive evidence."""
