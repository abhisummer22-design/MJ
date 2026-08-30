"""Execution lifecycle event definitions and notification dispatcher."""

import logging
from collections.abc import Callable, Coroutine
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now

logger = logging.getLogger("mj.execution.events")


class ToolExecutionStartedEvent(BaseModel):
    """Event emitted when tool execution begins."""

    type: str = "TOOL_STARTED"
    task_id: str | None = None
    step_id: str | None = None
    call_id: str
    tool_name: str
    arguments_summary: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: utc_now().isoformat())


class ToolExecutionCompletedEvent(BaseModel):
    """Event emitted when tool execution completes successfully (ready for verification)."""

    type: str = "TOOL_RESULT"
    task_id: str | None = None
    step_id: str | None = None
    call_id: str
    tool_name: str
    success: bool
    status: str
    verification_status: str = "PENDING"
    duration_ms: float | None = None
    timestamp: str = Field(default_factory=lambda: utc_now().isoformat())


class ToolExecutionFailedEvent(BaseModel):
    """Event emitted when tool execution fails."""

    type: str = "TOOL_FAILED"
    task_id: str | None = None
    step_id: str | None = None
    call_id: str
    tool_name: str
    error_code: str
    error_message: str
    timestamp: str = Field(default_factory=lambda: utc_now().isoformat())


_execution_listeners: list[Callable[[dict[str, Any]], Coroutine[Any, Any, None]]] = []


def register_execution_listener(
    listener: Callable[[dict[str, Any]], Coroutine[Any, Any, None]],
) -> None:
    """Register an asynchronous listener for execution progress events."""
    if listener not in _execution_listeners:
        _execution_listeners.append(listener)


def unregister_execution_listener(
    listener: Callable[[dict[str, Any]], Coroutine[Any, Any, None]],
) -> None:
    """Remove a registered execution listener."""
    if listener in _execution_listeners:
        _execution_listeners.remove(listener)


async def emit_execution_event(event_dict: dict[str, Any]) -> None:
    """Dispatch execution event to all registered WebSocket / UI listeners."""
    for listener in _execution_listeners:
        try:
            await listener(event_dict)
        except Exception as err:  # noqa: BLE001
            logger.warning(f"Error dispatching execution event: {err}")
