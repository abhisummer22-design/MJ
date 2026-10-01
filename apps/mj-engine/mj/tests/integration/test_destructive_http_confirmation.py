"""A destructive call that arrives over HTTP is confirmed, and only then happens.

`POST /system/files/operations` used to call the file service directly, so `{"operation": "delete"}` removed a
file over HTTP with no policy evaluation and nothing to approve: the exact request the assistant stops and asks
about went straight through when it arrived by HTTP instead. A first fix refused it (409), which was safe but
threw the capability away instead of adding the guard. This tests the guard.

What is asserted, at runtime, through the real routes and the real file service:

* posting a delete changes nothing on disk and answers 202 with a confirmation;
* approving that confirmation through `POST /confirmations/{id}/approve` is what performs the delete;
* rejecting it, or letting it run out of time, performs nothing;
* an approval for one file cannot be used against a different file, and cannot be replayed.

These run the real `AgentLoop`, permission engine, task store, confirmation service and the registered
`system.file_operations` tool, over a temporary database, the way `test_confirmation_flow.py` does.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from mj.agent import AgentController
from mj.agent.task_store import load_task, save_task
from mj.confirmation import ConfirmationService
from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import ConfirmationStatus, TaskStatus
from mj.main import create_app
from mj.persistence.database import DatabaseManager, get_db_session
from mj.persistence.models.confirmation import ConfirmationRecord

# ==========================================
# Helpers
# ==========================================


@pytest_asyncio.fixture(name="db")
async def database():
    """An in-memory database that the task store's own `get_db_manager()` lookups resolve to."""
    import mj.persistence.database as database_module

    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    previous = database_module._db_manager_instance
    database_module._db_manager_instance = manager
    yield manager
    database_module._db_manager_instance = previous
    await manager.close()


@pytest_asyncio.fixture(name="client")
async def api(db: DatabaseManager) -> AsyncIterator[AsyncClient]:
    """The real routes over the temporary database, and the real agent behind them."""
    app = create_app()

    async def session_override():
        async with db.session() as s:
            yield s

    app.dependency_overrides[get_db_session] = session_override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"X-MJ-Token": app.state.token_manager.token}
    ) as http:
        yield http


@pytest.fixture(name="controller")
def the_controller() -> AgentController:
    """A controller over the registered tools, so the delete that runs is the real one.

    Built here rather than reached through `get_default_agent_controller()` so its background jobs can be
    waited for: approving schedules the run, so "the file is gone" has to be checked after it has happened.
    """
    return AgentController()


@pytest.fixture(autouse=True)
def acting_through_it(controller: AgentController, monkeypatch: pytest.MonkeyPatch):
    """Both answer routes hand the answer to this controller, so approving here really does act."""
    monkeypatch.setattr("mj.agent.controller._default_agent_controller", controller)


async def delete(client: AsyncClient, path: Path, **extra: Any):
    """Ask for a file to be deleted over HTTP, the way any caller would."""
    return await client.post("/system/files/operations", json={"operation": "delete", "source": str(path), **extra})


async def stored(db: DatabaseManager, confirmation_id: str) -> ConfirmationItem:
    """The confirmation as a fresh session sees it, that is, as it was really saved."""
    async with db.session() as session:
        item = await ConfirmationService(session).get_confirmation(confirmation_id)
    assert item is not None
    return item


async def task_behind(db: DatabaseManager, item: ConfirmationItem) -> tuple[Any, str]:
    """The stored task this confirmation is bound to, and its status."""
    assert item.task_id is not None
    loaded = await load_task(item.task_id)
    assert loaded is not None, "the confirmation has no task behind it, so approving it could never run anything"
    return loaded


async def let_it_finish(controller: AgentController) -> None:
    """Wait until the background work the answer started has finished."""
    for _ in range(50):
        jobs = list(controller.confirmations._jobs)
        if not jobs:
            return
        await asyncio.gather(*jobs)


async def make_overdue(db: DatabaseManager, confirmation_id: str) -> None:
    """Move the expiry into the past, as if nobody had answered for that long."""
    async with db.session() as session:
        await session.execute(
            update(ConfirmationRecord)
            .where(ConfirmationRecord.confirmation_id == confirmation_id)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=5))
        )


def a_file(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.write_text("still here", encoding="utf-8")
    return path


# ==========================================
# Posting it
# ==========================================


@pytest.mark.asyncio
async def test_a_delete_over_http_is_held_rather_than_performed(client: AsyncClient, db: DatabaseManager, tmp_path):
    """The file is still there, and there is a real confirmation to answer."""
    victim = a_file(tmp_path, "held.txt")

    response = await delete(client, victim)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "AWAITING_CONFIRMATION"
    assert body["operation"] == "delete" and body["source"] == str(victim)
    assert victim.exists(), "the file was deleted before anybody approved it"

    item = await stored(db, body["confirmation_id"])
    assert item.status == ConfirmationStatus.PENDING
    assert item.tool_name == "system.file_operations"
    assert item.arguments_summary["operation"] == "delete"
    assert item.arguments_summary["source"] == str(victim)
    task, status = await task_behind(db, item)
    assert status == TaskStatus.AWAITING_CONFIRMATION.value
    assert task.steps[0].tool_call is not None
    assert task.steps[0].tool_call.tool_name == "system.file_operations"


@pytest.mark.asyncio
async def test_it_shows_up_in_the_pending_list_the_app_reads(client: AsyncClient, db: DatabaseManager, tmp_path):
    """The app asks for these on connect, so a question raised over HTTP is one it can show."""
    victim = a_file(tmp_path, "listed.txt")

    response = await delete(client, victim)

    pending = await client.get("/confirmations/pending")
    assert pending.status_code == 200
    assert [c["confirmation_id"] for c in pending.json()] == [response.json()["confirmation_id"]]


# ==========================================
# Approving it
# ==========================================


@pytest.mark.asyncio
async def test_approving_the_confirmation_is_what_deletes_the_file(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    """The whole point: the delete happens on approval, through the agent, not on the POST."""
    victim = a_file(tmp_path, "approved.txt")

    held = await delete(client, victim)
    assert victim.exists()

    approve = await client.post(f"/confirmations/{held.json()['confirmation_id']}/approve")
    assert approve.status_code == 200 and approve.json()["status"] == "APPROVED"
    await let_it_finish(controller)

    assert not victim.exists(), "the file was not deleted after the confirmation was approved"
    item = await stored(db, held.json()["confirmation_id"])
    _, status = await task_behind(db, item)
    assert status == TaskStatus.COMPLETED.value


@pytest.mark.asyncio
async def test_only_the_operation_that_was_approved_runs(
    client: AsyncClient, controller: AgentController, tmp_path
):
    """The task behind the approval holds this one call, and only this one is carried out."""
    victim = a_file(tmp_path, "single.txt")
    bystander = a_file(tmp_path, "bystander.txt")

    held = await delete(client, victim)
    await client.post(f"/confirmations/{held.json()['confirmation_id']}/approve")
    await let_it_finish(controller)

    assert not victim.exists()
    assert bystander.exists()


# ==========================================
# Not approving it
# ==========================================


@pytest.mark.asyncio
async def test_rejecting_the_confirmation_leaves_the_file_alone(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    victim = a_file(tmp_path, "declined.txt")

    held = await delete(client, victim)
    reject = await client.post(f"/confirmations/{held.json()['confirmation_id']}/reject", json={"reason": "no"})
    await let_it_finish(controller)

    assert reject.status_code == 200 and reject.json()["status"] == "REJECTED"
    assert victim.exists(), "the file was deleted although the confirmation was rejected"


@pytest.mark.asyncio
async def test_a_confirmation_nobody_answers_runs_out_of_time_without_deleting(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    """Expiry is not approval. The sweep marks it EXPIRED and the task is let go; the file stays."""
    victim = a_file(tmp_path, "unanswered.txt")

    held = await delete(client, victim)
    await make_overdue(db, held.json()["confirmation_id"])

    approve = await client.post(f"/confirmations/{held.json()['confirmation_id']}/approve")
    await let_it_finish(controller)

    assert approve.status_code == 400, "an expired confirmation was accepted"
    assert victim.exists(), "an expired confirmation deleted the file"
    item = await stored(db, held.json()["confirmation_id"])
    assert item.status == ConfirmationStatus.EXPIRED


@pytest.mark.asyncio
async def test_a_confirmation_that_expired_while_pending_is_never_offered_for_approval(
    client: AsyncClient, db: DatabaseManager, tmp_path
):
    """The pending list must not show a question whose window has closed."""
    victim = a_file(tmp_path, "lapsed.txt")

    held = await delete(client, victim)
    await make_overdue(db, held.json()["confirmation_id"])

    pending = await client.get("/confirmations/pending")

    assert pending.json() == [], "an expired confirmation was still being offered"
    assert victim.exists()


# ==========================================
# The approval is bound to the operation
# ==========================================


@pytest.mark.asyncio
async def test_an_approval_for_one_file_cannot_delete_a_different_one(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    """The binding: an approval names its source, so it is no use against another file.

    The stored plan is swapped for one naming a different file before the approval lands - which is exactly
    what a caller who got a confirmation for `report.txt` would have to achieve to delete `important.docx`.
    """
    approved_for = a_file(tmp_path, "report.txt")
    other = a_file(tmp_path, "important.docx")

    held = await delete(client, approved_for)
    item = await stored(db, held.json()["confirmation_id"])
    swapped, _ = await task_behind(db, item)
    assert swapped.steps[0].tool_call is not None
    swapped.steps[0].tool_call.arguments["source"] = str(other)

    await save_task(swapped, TaskStatus.AWAITING_CONFIRMATION)

    await client.post(f"/confirmations/{item.confirmation_id}/approve")
    await let_it_finish(controller)

    assert approved_for.exists(), "the file the approval really named was deleted after the plan was swapped"
    assert other.exists(), "an approval for one file deleted a different one"


@pytest.mark.asyncio
async def test_an_approval_cannot_be_replayed(client: AsyncClient, controller: AgentController, tmp_path):
    """Answering the same confirmation twice must not delete a second file or run the step again."""
    victim = a_file(tmp_path, "replay.txt")

    held = await delete(client, victim)
    confirmation_id = held.json()["confirmation_id"]
    first = await client.post(f"/confirmations/{confirmation_id}/approve")
    await let_it_finish(controller)
    second = await client.post(f"/confirmations/{confirmation_id}/approve")
    await let_it_finish(controller)

    assert first.status_code == 200
    assert second.status_code == 400, "an already approved confirmation was answered a second time"
    assert not victim.exists()


@pytest.mark.asyncio
async def test_an_approval_for_another_operation_is_refused(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    """An approval is bound to the operation as well as the file: it is not a general licence."""
    victim = a_file(tmp_path, "operation-bound.txt")

    held = await delete(client, victim)
    item = await stored(db, held.json()["confirmation_id"])
    swapped, _ = await task_behind(db, item)
    assert swapped.steps[0].tool_call is not None
    swapped.steps[0].tool_call.arguments["operation"] = "move"
    swapped.steps[0].tool_call.arguments["destination"] = str(tmp_path / "moved-away.txt")

    await save_task(swapped, TaskStatus.AWAITING_CONFIRMATION)

    await client.post(f"/confirmations/{item.confirmation_id}/approve")
    await let_it_finish(controller)

    assert victim.exists(), "an approval to delete was used to move the file instead"


# ==========================================
# What did not change
# ==========================================


@pytest.mark.asyncio
async def test_retrying_the_held_task_does_not_run_it_without_approval(
    client: AsyncClient, db: DatabaseManager, controller: AgentController, tmp_path
):
    """`POST /tasks/{id}/retry` puts a task back to pending and re-runs it with no approval attached.

    So it must stop at the same question rather than treat "the user asked for this once" as consent: a held
    task retried is a second request for the same delete, and only an approval answers it.
    """
    victim = a_file(tmp_path, "retried.txt")

    held = await delete(client, victim)
    item = await stored(db, held.json()["confirmation_id"])
    task, _ = await task_behind(db, item)

    retried = await client.post(f"/tasks/{task.task_id}/retry")
    await let_it_finish(controller)

    assert retried.status_code in (200, 400, 409)
    assert victim.exists(), "retrying the held task deleted the file with nobody having approved it"
    # The retry asked again rather than proceeding. It raises a second question rather than reusing the first
    # one (the loop raises a fresh confirmation per attempt, as it does for any re-run), so the answer to this
    # is that every open question is still a question - none of them is an approval, and `ConfirmationFlow`
    # already knows to leave the task alone while another question for it is open.
    pending = await client.get("/confirmations/pending")
    assert item.confirmation_id in [c["confirmation_id"] for c in pending.json()]
    assert all(c["status"] == "PENDING" for c in pending.json())


@pytest.mark.asyncio
async def test_a_question_nobody_can_answer_is_not_raised_at_all(
    client: AsyncClient, db: DatabaseManager, tmp_path, monkeypatch: pytest.MonkeyPatch
):
    """If the question cannot be recorded, nothing may be done - and the caller is told it was not.

    A 202 here would promise an approval nothing could honour, which is the same fault as the original
    vulnerability in a quieter voice: the caller believes the delete is queued and it never happens.
    """
    async def no_task_store(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("mj.agent.task_store.save_task", no_task_store)
    victim = a_file(tmp_path, "unrecordable.txt")

    response = await delete(client, victim)

    assert response.status_code == 503, response.text
    assert victim.exists()
    assert (await client.get("/confirmations/pending")).json() == []


@pytest.mark.asyncio
async def test_a_rename_is_still_performed_at_once(client: AsyncClient, tmp_path):
    """Only the destructive calls are held. A rename needs no question, so it still runs and answers 200."""
    src = a_file(tmp_path, "before.txt")
    dst = tmp_path / "after.txt"

    response = await client.post(
        "/system/files/operations", json={"operation": "rename", "source": str(src), "destination": str(dst)}
    )

    assert response.status_code == 200 and response.json()["status"] == "COMPLETED"
    assert not src.exists() and dst.exists()


@pytest.mark.asyncio
async def test_a_delete_dry_run_still_answers_without_asking(client: AsyncClient, tmp_path):
    """Checking what a delete would do touches no disk, so it must not raise a question either."""
    victim = a_file(tmp_path, "dry.txt")

    response = await delete(client, victim, dry_run=True)

    assert response.status_code == 200 and response.json()["status"] == "DRY_RUN"
    assert victim.exists()
    pending = await client.get("/confirmations/pending")
    assert pending.json() == []