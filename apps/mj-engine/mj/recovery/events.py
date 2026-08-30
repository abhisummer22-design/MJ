"""Self-healing progress events emitted over WebSocket / audit bus."""

import logging
from typing import Any

from mj.domain.common import utc_now
from mj.execution.events import emit_execution_event

logger = logging.getLogger("mj.recovery.events")


async def emit_recovery_event(event_type: str, payload: dict[str, Any]) -> None:
    """Helper to dispatch structured recovery events to WebSocket listeners."""
    data = {
        "type": event_type,
        "timestamp": utc_now().isoformat(),
        **payload,
    }
    await emit_execution_event(data)
