"""Unit tests for the /tasks listing and resume endpoints (Phase 6.4/6.5)."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.domain.enums import TaskStatus
from mj.main import create_app
from mj.persistence.database import get_db_manager
from mj.persistence.repositories.task_repository import TaskRepository

STEP_DONE = {
    "step_id": "step_1",
    "task_id": "task_x",
    "sequence": 0,
    "description": "Open Notepad",
    "status": "COMPLETED",
    "tool_call": {
        "call_id": "c1",
        "tool_name": "system.open_application",
        "arguments": {"application": "Notepad"},
        "task_id": "task_x",
        "step_id": "step_1",
    },
}
STEP_PENDING = {
    "step_id": "step_2",
    "task_id": "task_x",
    "sequence": 1,
    "description": "Set volume",
    "status": "PENDING",
    "tool_call": {
        "call_id": "c2",
        "tool_name": "system.set_volume",
        "arguments": {"value": 30},
        "task_id": "task_x",
        "step_id": "step_2",
    },
}


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    settings = Settings(
        APP_NAME="MJ-Tasks-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as c:
        yield c


async def _seed(task_id: str, status: str, steps: list[dict]) -> None:
    async with get_db_manager().session() as db:
        await TaskRepository(db).upsert(
            task_id=task_id,
            session_id="default-session",
            user_request="notepad kholo aur volume 30 kar do",
            status=status,
            steps_json=steps,
        )


@pytest.mark.asyncio
async def test_list_tasks_reports_progress(client: TestClient):
    await _seed("task_x", TaskStatus.PAUSED.value, [STEP_DONE, STEP_PENDING])

    body = client.get("/tasks").json()

    assert len(body["tasks"]) == 1
    task = body["tasks"][0]
    assert task["task_id"] == "task_x"
    assert task["status"] == "PAUSED"
    assert task["resumable"] is True
    assert task["total_steps"] == 2
    assert task["completed_steps"] == 1


@pytest.mark.asyncio
async def test_resumable_only_filter_excludes_finished_tasks(client: TestClient):
    await _seed("task_done", TaskStatus.COMPLETED.value, [STEP_DONE])
    await _seed("task_paused", TaskStatus.PAUSED.value, [STEP_DONE, STEP_PENDING])

    body = client.get("/tasks", params={"resumable_only": True}).json()

    assert [t["task_id"] for t in body["tasks"]] == ["task_paused"]


@pytest.mark.asyncio
async def test_task_detail_lists_steps(client: TestClient):
    await _seed("task_x", TaskStatus.PAUSED.value, [STEP_DONE, STEP_PENDING])

    body = client.get("/tasks/task_x").json()

    assert [s["step_id"] for s in body["steps"]] == ["step_1", "step_2"]
    assert body["steps"][0]["tool_name"] == "system.open_application"
    assert body["steps"][1]["status"] == "PENDING"


@pytest.mark.asyncio
async def test_remaining_steps_endpoint(client: TestClient):
    await _seed("task_x", TaskStatus.PAUSED.value, [STEP_DONE, STEP_PENDING])

    body = client.get("/tasks/task_x/remaining").json()

    assert body["remaining_steps"] == 1
    assert body["status"] == "PAUSED"


@pytest.mark.asyncio
async def test_stored_but_unreadable_task_is_not_reported_as_missing(client: TestClient):
    """Found live: a row whose saved plan will not parse was reported as "not found",
    contradicting the listing endpoint that happily showed the very same task."""
    await _seed("task_broken", TaskStatus.PAUSED.value, [{"status": "COMPLETED"}, {"status": "PENDING"}])

    listed = client.get("/tasks").json()["tasks"]
    assert any(t["task_id"] == "task_broken" for t in listed)

    res = client.post("/tasks/task_broken/resume")

    assert res.status_code != 404
    assert "could not be read" in res.json()["error"]["message"]


def test_unknown_task_returns_404(client: TestClient):
    assert client.get("/tasks/task_nope").status_code == 404
    assert client.post("/tasks/task_nope/resume").status_code == 404


@pytest.mark.asyncio
async def test_completed_task_cannot_be_resumed(client: TestClient):
    await _seed("task_done", TaskStatus.COMPLETED.value, [STEP_DONE])

    body = client.post("/tasks/task_done/resume").json()

    assert "cannot be resumed" in body["summary"]


def test_tasks_endpoints_require_auth():
    settings = Settings(APP_NAME="MJ-Tasks-Test", APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as unauthenticated:
        assert unauthenticated.get("/tasks").status_code == 401
        assert unauthenticated.post("/tasks/t1/cancel").status_code == 401
        assert unauthenticated.post("/tasks/t1/dismiss").status_code == 401
        assert unauthenticated.post("/tasks/t1/retry").status_code == 401


@pytest.mark.asyncio
async def test_cancel_task_endpoint(client: TestClient):
    await _seed("task_to_cancel", TaskStatus.PAUSED.value, [STEP_DONE, STEP_PENDING])

    res = client.post("/tasks/task_to_cancel/cancel")
    assert res.status_code == 200
    data = res.json()
    assert data["task_id"] == "task_to_cancel"
    assert data["status"] == "CANCELLED"

    detail = client.get("/tasks/task_to_cancel").json()
    assert detail["status"] == "CANCELLED"


@pytest.mark.asyncio
async def test_dismiss_task_endpoint(client: TestClient):
    await _seed("task_to_dismiss", TaskStatus.FAILED.value, [STEP_DONE])

    res = client.post("/tasks/task_to_dismiss/dismiss")
    assert res.status_code == 200
    data = res.json()
    assert data["task_id"] == "task_to_dismiss"
    assert data["status"] == "CANCELLED"


@pytest.mark.asyncio
async def test_retry_task_endpoint(client: TestClient):
    await _seed("task_to_retry", TaskStatus.FAILED.value, [STEP_PENDING])

    res = client.post("/tasks/task_to_retry/retry")
    assert res.status_code == 200
    data = res.json()
    assert data["task_id"] == "task_to_retry"
