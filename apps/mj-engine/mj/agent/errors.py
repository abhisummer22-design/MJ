"""Exceptions for Agent Loop and Continuous Task Control."""

from typing import Any


class AgentLoopError(Exception):
    """Base exception for Agent Loop operational failures."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class MaxIterationsExceededError(AgentLoopError):
    """Raised when the loop exceeds AGENT_MAX_ITERATIONS limit."""


class AgentRunTimeoutError(AgentLoopError):
    """Raised when the agent run exceeds AGENT_RUN_TIMEOUT_SECONDS."""


class AgentCancelledError(AgentLoopError):
    """Raised when cancellation was requested and verified at a loop checkpoint."""


class DuplicateRunError(AgentLoopError):
    """Raised when an agent run is already executing concurrently on the same session."""
