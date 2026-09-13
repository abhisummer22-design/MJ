"""Unit tests for proactive suggestions (Phase 6.7).

The property that matters most here is the gate: with the preference off, MJ must not
look at the user's system at all, and must never act on what it noticed.
"""

from collections.abc import Generator
from typing import Any, ClassVar

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.main import create_app
from mj.persistence.database import DatabaseManager
from mj.preferences import invalidate_cache, save_preferences
from mj.proactive import Suggestion, SuggestionAction, SuggestionKind, collect_suggestions
from mj.proactive.observers import (
    DISK_WARNING_PERCENT,
    observe_failed_tasks,
    observe_resumable_tasks,
    observe_system_health,
)
from mj.proactive.service import DEFAULT_OBSERVERS


@pytest_asyncio.fixture
async def db_manager():
    """An isolated database that the observers' own get_db_manager() lookup resolves to.

    task_store and the confirmation observer open their own sessions through the
    process-wide manager, so pointing that at this in-memory database is what makes
    them exercise the real code path instead of a bypass.
    """
    import mj.persistence.database as database_module

    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    previous = database_module._db_manager_instance
    database_module._db_manager_instance = manager
    invalidate_cache()

    yield manager

    database_module._db_manager_instance = previous
    invalidate_cache()
    await manager.close()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    settings = Settings(
        APP_NAME="MJ-Proactive-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)
    invalidate_cache()
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as c:
        yield c
    invalidate_cache()


def _suggestion(sid: str = "s1") -> Suggestion:
    return Suggestion(id=sid, kind=SuggestionKind.SYSTEM_HEALTH, title="Something")


# ==========================================
# The opt-in gate
# ==========================================


@pytest.mark.asyncio
async def test_nothing_is_collected_when_not_opted_in(db_manager: DatabaseManager):
    """Default is off, and off means observers never even run."""
    ran = False

    async def observer() -> list[Suggestion]:
        nonlocal ran
        ran = True
        return [_suggestion()]

    result = await collect_suggestions(observers=(observer,))

    assert result == []
    assert ran is False


@pytest.mark.asyncio
async def test_suggestions_are_collected_once_opted_in(db_manager: DatabaseManager):
    async with db_manager.session() as db:
        await save_preferences({"proactive_enabled": True}, db)

    async def observer() -> list[Suggestion]:
        return [_suggestion()]

    result = await collect_suggestions(observers=(observer,))

    assert [s.id for s in result] == ["s1"]


@pytest.mark.asyncio
async def test_one_failing_observer_does_not_hide_the_others(db_manager: DatabaseManager):
    async with db_manager.session() as db:
        await save_preferences({"proactive_enabled": True}, db)

    async def broken() -> list[Suggestion]:
        raise RuntimeError("observer exploded")

    async def working() -> list[Suggestion]:
        return [_suggestion("survivor")]

    result = await collect_suggestions(observers=(broken, working))

    assert [s.id for s in result] == ["survivor"]


# ==========================================
# Suggestions never act
# ==========================================


def test_a_suggestion_carries_an_action_but_cannot_perform_it():
    """A suggestion names what the user may trigger; it has no way to run anything."""
    suggestion = Suggestion(
        id="task:t1",
        kind=SuggestionKind.RESUMABLE_TASK,
        title="Unfinished task",
        action=SuggestionAction.RESUME_TASK,
        action_target="t1",
    )

    assert suggestion.action == SuggestionAction.RESUME_TASK
    assert not any(callable(getattr(suggestion, name, None)) for name in ("run", "execute", "apply"))


def test_default_observers_are_all_read_only_names():
    """Guard against an observer that acts being added to the default set by mistake."""
    for observer in DEFAULT_OBSERVERS:
        assert observer.__name__.startswith("observe_")


# ==========================================
# Individual observers
# ==========================================


@pytest.mark.asyncio
async def test_resumable_task_observer_reports_progress(db_manager: DatabaseManager):
    from mj.domain.enums import TaskStatus
    from mj.persistence.repositories.task_repository import TaskRepository

    async with db_manager.session() as db:
        await TaskRepository(db).upsert(
            task_id="task_1",
            session_id="default-session",
            user_request="notepad kholo aur volume 30 kar do",
            status=TaskStatus.PAUSED.value,
            steps_json=[{"status": "COMPLETED"}, {"status": "PENDING"}],
        )

    suggestions = await observe_resumable_tasks()

    assert len(suggestions) == 1
    assert suggestions[0].action == SuggestionAction.RESUME_TASK
    assert suggestions[0].action_target == "task_1"
    assert "1 of 2 steps" in suggestions[0].detail


@pytest.mark.asyncio
async def test_resumable_task_observer_is_quiet_when_nothing_is_pending(db_manager: DatabaseManager):
    assert await observe_resumable_tasks() == []


@pytest.mark.asyncio
async def test_resumable_task_observer_ignores_zero_step_tasks(db_manager: DatabaseManager):
    """Zero-step protection: tasks stopped at 0 of X steps must NOT be surfaced as resumable."""
    from mj.domain.enums import TaskStatus
    from mj.persistence.repositories.task_repository import TaskRepository

    async with db_manager.session() as db:
        await TaskRepository(db).upsert(
            task_id="task_zero",
            session_id="default-session",
            user_request="system.open_application(Discord)",
            status=TaskStatus.PAUSED.value,
            steps_json=[{"status": "PENDING"}],
        )

    suggestions = await observe_resumable_tasks()
    assert suggestions == []


@pytest.mark.asyncio
async def test_observe_failed_tasks_surfaces_failed_task(db_manager: DatabaseManager):
    """Failed tasks are surfaced with RETRY_TASK and DISMISS_TASK actions."""
    from mj.domain.enums import TaskStatus
    from mj.persistence.repositories.task_repository import TaskRepository

    async with db_manager.session() as db:
        await TaskRepository(db).upsert(
            task_id="task_fail",
            session_id="default-session",
            user_request="system.find_window(Rabbit)",
            status=TaskStatus.FAILED.value,
            steps_json=[{"status": "FAILED"}],
            error_message="Window not found",
        )

    suggestions = await observe_failed_tasks()
    assert len(suggestions) == 1
    assert suggestions[0].kind == SuggestionKind.FAILED_TASK
    assert suggestions[0].action == SuggestionAction.RETRY_TASK
    assert suggestions[0].secondary_action == SuggestionAction.DISMISS_TASK
    assert suggestions[0].action_target == "task_fail"


@pytest.mark.asyncio
async def test_observe_failed_tasks_ignores_stale_zero_step_interrupted_tasks(db_manager: DatabaseManager):
    """Stale 0-step interrupted tasks (INTERRUPTED_BEFORE_FIRST_STEP) must never create notifications."""
    from mj.domain.enums import TaskStatus
    from mj.persistence.repositories.task_repository import TaskRepository

    async with db_manager.session() as db:
        await TaskRepository(db).upsert(
            task_id="stale_voice_task",
            session_id="default-session",
            user_request="system.find_window(Discord)",
            status=TaskStatus.FAILED.value,
            summary="Interrupted before completing first step.",
            error_message="INTERRUPTED_BEFORE_FIRST_STEP",
            steps_json=[{"status": "PENDING"}],
        )

    suggestions = await observe_failed_tasks()
    assert suggestions == []


@pytest.mark.asyncio
async def test_observe_failed_tasks_ignores_dismissed_or_non_notifiable_tasks(db_manager: DatabaseManager):
    """Tasks explicitly dismissed or marked non-notifiable must never create notifications."""
    from mj.domain.enums import TaskStatus
    from mj.persistence.repositories.task_repository import TaskRepository

    async with db_manager.session() as db:
        await TaskRepository(db).upsert(
            task_id="dismissed_task_1",
            session_id="default-session",
            user_request="some request",
            status=TaskStatus.FAILED.value,
            steps_json=[],
            context_json={"dismissed": True},
            error_message="SOME_ERROR",
        )
        await TaskRepository(db).upsert(
            task_id="non_notifiable_task_2",
            session_id="default-session",
            user_request="some request 2",
            status=TaskStatus.FAILED.value,
            steps_json=[],
            context_json={"notifiable": False},
            error_message="SOME_ERROR",
        )
        await TaskRepository(db).upsert(
            task_id="summary_dismissed_task_3",
            session_id="default-session",
            user_request="some request 3",
            status=TaskStatus.FAILED.value,
            steps_json=[],
            summary="Task dismissed by user.",
            error_message="SOME_ERROR",
        )

    suggestions = await observe_failed_tasks()
    assert suggestions == []


@pytest.mark.asyncio
async def test_health_observer_warns_on_a_nearly_full_disk(monkeypatch: pytest.MonkeyPatch):
    from mj.tools.system.overview.models import DiskOverview, HealthStatus

    class _Snapshot:
        health_status = HealthStatus.HEALTHY
        health_reasons: ClassVar[list[str]] = []
        disk = DiskOverview(
            total_bytes=1000,
            used_bytes=960,
            free_bytes=40,
            percent=96.0,
            mount_point="C:",
        )

    async def fake_overview(self: Any, **_kwargs: Any) -> Any:
        return _Snapshot()

    monkeypatch.setattr("mj.tools.system.overview.service.SystemOverviewService.get_overview", fake_overview)

    suggestions = await observe_system_health()

    assert len(suggestions) == 1
    assert "nearly full" in suggestions[0].title
    assert suggestions[0].action == SuggestionAction.NONE


@pytest.mark.asyncio
async def test_health_observer_is_quiet_on_a_healthy_system(monkeypatch: pytest.MonkeyPatch):
    from mj.tools.system.overview.models import DiskOverview, HealthStatus

    class _Snapshot:
        health_status = HealthStatus.HEALTHY
        health_reasons: ClassVar[list[str]] = []
        disk = DiskOverview(
            total_bytes=1000,
            used_bytes=100,
            free_bytes=900,
            percent=DISK_WARNING_PERCENT - 20,
            mount_point="C:",
        )

    async def fake_overview(self: Any, **_kwargs: Any) -> Any:
        return _Snapshot()

    monkeypatch.setattr("mj.tools.system.overview.service.SystemOverviewService.get_overview", fake_overview)

    assert await observe_system_health() == []


# ==========================================
# API
# ==========================================


def test_endpoint_reports_disabled_by_default(client: TestClient):
    body = client.get("/proactive/suggestions").json()

    assert body["enabled"] is False
    assert body["suggestions"] == []


def test_endpoint_reflects_the_preference(client: TestClient):
    client.put("/preferences", json={"proactive_enabled": True})

    body = client.get("/proactive/suggestions").json()

    assert body["enabled"] is True


def test_endpoint_requires_auth():
    settings = Settings(APP_NAME="MJ-Proactive-Test", APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as unauthenticated:
        assert unauthenticated.get("/proactive/suggestions").status_code == 401
