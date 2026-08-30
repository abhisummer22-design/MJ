"""Confirmation event payloads and notification dispatchers for WebSocket / API."""

from collections.abc import Callable, Coroutine
from typing import Any

from pydantic import BaseModel

from mj.confirmation.models import ConfirmationItem
from mj.domain.common import utc_now


class ConfirmationRequestedEvent(BaseModel):
    """Event payload emitted when high-risk action enters AWAITING_CONFIRMATION."""

    type: str = "CONFIRMATION_REQUESTED"
    confirmation_id: str
    task_id: str | None = None
    step_id: str | None = None
    tool_name: str
    risk_level: str
    title: str
    description: str
    target: str
    arguments_summary: dict[str, Any]
    status: str = "PENDING"
    created_at: str
    expires_at: str | None = None


class ConfirmationResolvedEvent(BaseModel):
    """Event payload emitted when user approves, rejects, expires, or cancels confirmation."""

    type: str = "CONFIRMATION_RESOLVED"
    confirmation_id: str
    task_id: str | None = None
    status: str
    resolved_by: str | None = None
    resolved_at: str


# Optional global async listener registry
_listeners: list[Callable[[dict[str, Any]], Coroutine[Any, Any, None]]] = []


def register_confirmation_listener(
    listener: Callable[[dict[str, Any]], Coroutine[Any, Any, None]],
) -> None:
    """Register an asynchronous listener for confirmation events (e.g. WebSocket router)."""
    if listener not in _listeners:
        _listeners.append(listener)


def unregister_confirmation_listener(
    listener: Callable[[dict[str, Any]], Coroutine[Any, Any, None]],
) -> None:
    """Remove a registered confirmation listener."""
    if listener in _listeners:
        _listeners.remove(listener)


import logging

logger = logging.getLogger("mj.confirmation.events")


async def emit_confirmation_requested(item: ConfirmationItem) -> None:
    """Emit CONFIRMATION_REQUESTED event to all registered listeners."""
    event = ConfirmationRequestedEvent(
        confirmation_id=item.confirmation_id,
        task_id=item.task_id,
        step_id=item.step_id,
        tool_name=item.tool_name,
        risk_level=item.risk_level.value,
        title=item.title,
        description=item.description,
        target=item.target,
        arguments_summary=item.arguments_summary,
        status=item.status.value,
        created_at=item.created_at.isoformat(),
        expires_at=item.expires_at.isoformat() if item.expires_at else None,
    )
    payload = event.model_dump()
    for listener in _listeners:
        try:
            await listener(payload)
        except Exception as err:  # noqa: BLE001
            logger.warning(f"Error in confirmation listener: {err}")


async def emit_confirmation_resolved(item: ConfirmationItem) -> None:
    """Emit CONFIRMATION_RESOLVED event to all registered listeners."""
    event = ConfirmationResolvedEvent(
        confirmation_id=item.confirmation_id,
        task_id=item.task_id,
        status=item.status.value,
        resolved_by=item.resolved_by,
        resolved_at=item.resolved_at.isoformat() if item.resolved_at else utc_now().isoformat(),
    )
    payload = event.model_dump()
    for listener in _listeners:
        try:
            await listener(payload)
        except Exception as err:  # noqa: BLE001
            logger.warning(f"Error in confirmation listener: {err}")
