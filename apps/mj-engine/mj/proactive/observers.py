"""Observers that turn existing engine state into suggestions.

Each observer only reads state MJ already keeps for other reasons - stored tasks,
a system snapshot, pending confirmations. Nothing here starts collecting anything new
about the user, and nothing here acts.
"""

from __future__ import annotations

from mj.core.logging import get_logger
from mj.proactive.models import Suggestion, SuggestionAction, SuggestionKind, SuggestionSeverity

logger = get_logger("mj.proactive.observers")

DISK_WARNING_PERCENT = 90.0
"""Disk utilisation at which running out of space stops being hypothetical."""


async def observe_resumable_tasks(limit: int = 5) -> list[Suggestion]:
    """Surface tasks that stopped part-way and can still be finished."""
    from mj.agent.task_store import RESUMABLE_STATUSES, list_tasks

    records = await list_tasks(statuses=list(RESUMABLE_STATUSES), limit=limit)
    suggestions: list[Suggestion] = []
    for record in records:
        steps = record.steps_json or []
        done = sum(1 for s in steps if s.get("status") == "COMPLETED")
        suggestions.append(
            Suggestion(
                id=f"task:{record.id}",
                kind=SuggestionKind.RESUMABLE_TASK,
                title="Unfinished task",
                detail=f'"{record.user_request}" stopped after {done} of {len(steps)} steps.',
                severity=SuggestionSeverity.INFO,
                action=SuggestionAction.RESUME_TASK,
                action_target=record.id,
            )
        )
    return suggestions


async def observe_system_health() -> list[Suggestion]:
    """Surface a system under real strain, or a disk about to fill up."""
    from mj.tools.system.overview.models import HealthStatus
    from mj.tools.system.overview.service import SystemOverviewService

    overview = await SystemOverviewService().get_overview(include_processes=False, include_disk=True)
    suggestions: list[Suggestion] = []

    if overview.health_status in (HealthStatus.HIGH_LOAD, HealthStatus.CRITICAL_LOAD):
        reasons = "; ".join(overview.health_reasons) or "CPU and memory are under sustained load."
        suggestions.append(
            Suggestion(
                id=f"health:{overview.health_status.value}",
                kind=SuggestionKind.SYSTEM_HEALTH,
                title=f"System under {overview.health_status.value.replace('_', ' ').lower()}",
                detail=reasons,
                severity=SuggestionSeverity.WARNING,
            )
        )

    if overview.disk and overview.disk.percent >= DISK_WARNING_PERCENT:
        free_gb = overview.disk.free_bytes / (1024**3)
        suggestions.append(
            Suggestion(
                id=f"disk:{overview.disk.mount_point}",
                kind=SuggestionKind.SYSTEM_HEALTH,
                title=f"{overview.disk.mount_point} is nearly full",
                detail=f"{overview.disk.percent:.0f}% used, {free_gb:.1f} GB free.",
                severity=SuggestionSeverity.WARNING,
            )
        )

    return suggestions


async def observe_pending_confirmations() -> list[Suggestion]:
    """Surface actions that are blocked waiting on the user's approval."""
    from mj.confirmation.service import ConfirmationService
    from mj.persistence.database import get_db_manager

    async with get_db_manager().session() as db:
        pending = await ConfirmationService(db).list_pending_confirmations()

    if not pending:
        return []

    names = ", ".join(sorted({c.tool_name for c in pending})[:3])
    return [
        Suggestion(
            id="confirmations:pending",
            kind=SuggestionKind.PENDING_CONFIRMATION,
            title=f"{len(pending)} action(s) waiting for your approval",
            detail=f"Nothing runs until you decide: {names}.",
            severity=SuggestionSeverity.WARNING,
            action=SuggestionAction.REVIEW_CONFIRMATIONS,
        )
    ]
