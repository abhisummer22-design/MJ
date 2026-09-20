"""Expires the confirmations nobody answered, and lets the tasks that were waiting for them go.

A confirmation is only worth answering for a few minutes. Before this, expiry was checked only when someone tried to
approve, and the mark was rolled back by the very error that refused the approval. So an unanswered confirmation stayed
PENDING for ever: its task waited for ever, the screen kept a stale "Running" card and a modal nobody could use, and
every launch could bring the old question back.

`sweep_once` does the work; `run_confirmation_sweeper` repeats it while the engine runs (the first pass straight away,
which also tidies up whatever an earlier session left behind).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from mj.confirmation.models import ConfirmationItem
from mj.confirmation.service import ConfirmationService
from mj.core.config import Settings

logger = logging.getLogger("mj.confirmation.sweeper")

Settle = Callable[[ConfirmationItem], Awaitable[Any]]
"""What to do about a confirmation that expired: the agent cancels the task that was waiting for it."""


async def sweep_once(*, settings: Settings | None = None, settle: Settle | None = None) -> list[ConfirmationItem]:
    """Expire every overdue confirmation and cancel its waiting task. Returns what was expired."""
    from mj.persistence.database import get_db_manager

    async with get_db_manager().session() as db:
        expired = await ConfirmationService(db).expire_overdue_confirmations()
    if not expired:
        return []

    let_go = settle
    if let_go is None:
        from mj.agent.controller import get_default_agent_controller

        controller = get_default_agent_controller()

        async def let_go(item: ConfirmationItem) -> Any:
            return await controller.settle_confirmation(item, settings)

    for item in expired:
        try:
            await let_go(item)
        except Exception:
            logger.warning(
                "Could not let go of the task waiting for confirmation %s", item.confirmation_id, exc_info=True
            )
    logger.info("Expired %d confirmation(s) nobody answered in time.", len(expired))
    return expired


async def run_confirmation_sweeper(
    interval_seconds: float, *, settings: Settings | None = None, settle: Settle | None = None
) -> None:
    """Sweep now, then every `interval_seconds`, until cancelled. A failed sweep is logged and the next one still runs."""
    while True:
        try:
            await sweep_once(settings=settings, settle=settle)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Confirmation sweep failed", exc_info=True)
        await asyncio.sleep(interval_seconds)
