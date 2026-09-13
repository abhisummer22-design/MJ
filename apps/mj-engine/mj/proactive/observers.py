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
        ctx = record.context_json or {}
        if ctx.get("dismissed") is True or ctx.get("notifiable") is False:
            continue
        if record.summary and "dismissed" in record.summary.lower():
            continue
        steps = record.steps_json or []
        done = sum(1 for s in steps if s.get("status") == "COMPLETED")
        # Zero-step protection: tasks that stopped at 0 of X steps never made progress
        # and should not be offered as resumable unfinished tasks.
        if done == 0:
            continue
        suggestions.append(
            Suggestion(
                id=f"task:{record.id}",
                kind=SuggestionKind.RESUMABLE_TASK,
                title="Unfinished task",
                detail=f'"{record.user_request}" stopped after {done} of {len(steps)} steps.',
                severity=SuggestionSeverity.INFO,
                action=SuggestionAction.RESUME_TASK,
                action_target=record.id,
                secondary_action=SuggestionAction.CANCEL_TASK,
                status=record.status,
            )
        )
    return suggestions


async def observe_failed_tasks(limit: int = 5) -> list[Suggestion]:
    """Surface recently failed tasks so the user can choose to retry or dismiss."""
    from mj.agent.task_store import list_tasks
    from mj.domain.enums import TaskStatus

    records = await list_tasks(statuses=[TaskStatus.FAILED.value], limit=limit)
    suggestions: list[Suggestion] = []
    for record in records:
        ctx = record.context_json or {}
        if ctx.get("dismissed") is True or ctx.get("notifiable") is False:
            continue
        if record.summary and "dismissed" in record.summary.lower():
            continue
        # Stale 0-step interrupted tasks recover to FAILED across restarts,
        # but do not repeatedly create notifications
        if record.error_message == "INTERRUPTED_BEFORE_FIRST_STEP":
            continue
        if record.summary and "interrupted before completing first step" in record.summary.lower():
            continue
        reason = record.summary or record.error_message or "Task execution failed."
        suggestions.append(
            Suggestion(
                id=f"task:{record.id}",
                kind=SuggestionKind.FAILED_TASK,
                title="Failed task",
                detail=f'"{record.user_request}" — {reason}',
                severity=SuggestionSeverity.WARNING,
                action=SuggestionAction.RETRY_TASK,
                action_target=record.id,
                secondary_action=SuggestionAction.DISMISS_TASK,
                status=record.status,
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
