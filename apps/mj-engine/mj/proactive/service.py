"""Collecting proactive suggestions, gated on the user's explicit opt-in.

Proactive assistance is off until the user turns it on. That gate is checked here,
once, before any observer runs - so with the preference off MJ does not even look at
the user's system, let alone speak up about it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from mj.core.logging import get_logger
from mj.preferences import load_preferences
from mj.proactive.models import Suggestion
from mj.proactive.observers import (
    observe_failed_tasks,
    observe_pending_confirmations,
    observe_resumable_tasks,
    observe_system_health,
)

logger = get_logger("mj.proactive.service")

Observer = Callable[[], Awaitable[list[Suggestion]]]

DEFAULT_OBSERVERS: tuple[Observer, ...] = (
    observe_resumable_tasks,
    observe_failed_tasks,
    observe_pending_confirmations,
    observe_system_health,
)


async def collect_suggestions(observers: tuple[Observer, ...] | None = None) -> list[Suggestion]:
    """Return everything MJ has noticed, or nothing at all when not opted in."""
    preferences = await load_preferences()
    if not preferences.proactive_enabled:
        return []

    suggestions: list[Suggestion] = []
    seen_ids: set[str] = set()
    for observer in observers or DEFAULT_OBSERVERS:
        try:
            obs_suggestions = await observer()
            for s in obs_suggestions:
                if s.id not in seen_ids:
                    seen_ids.add(s.id)
                    suggestions.append(s)
        except Exception:
            # One observer failing is not a reason to hide everything else MJ noticed.
            logger.warning("Proactive observer %s failed", getattr(observer, "__name__", observer), exc_info=True)
    return suggestions
