"""The life of a confirmation that nobody answers, and what the screen is told when one is answered.

Four things were wrong together, and each hid the others:

* A confirmation never expired for real. Expiry was only checked when someone tried to approve, and the mark it made
  was rolled back by the very error that refused the approval, so an unanswered question stayed PENDING for ever.
* The task behind it stayed AWAITING_CONFIRMATION for ever.
* Declining (or expiring) ended the task outside the agent loop, so the loop's closing event never came and the
  screen kept its "Running, step 1 of 1" card and its busy orb.
* The list of pending confirmations, which the app reads when it starts, was a bare list the app then read as an
  object: nothing was ever restored. (The app side is tested in the desktop tests; this side pins the shape.)

These tests run the real controller, permission engine, task store and confirmation service over an in-memory
database, the same way test_confirmation_flow.py does.
"""

import asyncio
import contextlib
import re
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from mj.agent.models import AgentResult
from mj.agent.policy import AgentPolicyConfig
from mj.agent.task_store import cancel_task, load_task
from mj.confirmation import ConfirmationCreateRequest, ConfirmationService
from mj.confirmation.events import register_confirmation_listener, unregister_confirmation_listener
from mj.confirmation.models import ConfirmationItem
from mj.confirmation.policy import ConfirmationExpiredError, InvalidConfirmationStateError
from mj.confirmation.sweeper import run_confirmation_sweeper, sweep_once
from mj.core.config import Settings
from mj.domain.enums import ConfirmationStatus, TaskStatus, TaskStepStatus
from mj.main import create_app
from mj.persistence.database import DatabaseManager, get_db_session
from mj.persistence.models.confirmation import ConfirmationRecord
from mj.persistence.repositories.confirmation_repository import ConfirmationRepository
from mj.tests.unit.test_confirmation_flow import SESSION, Rig, database, delete_step, open_step  # noqa: F401 - registers `db`
from mj.tests.unit.test_llm_turn import FakeProvider
from mj.tests.unit.test_llm_turn import text as model_says

# ==========================================
# Helpers
# ==========================================


async def make_overdue(db: DatabaseManager, confirmation_id: str, by: timedelta = timedelta(seconds=5)) -> None:
    """Move the confirmation's expiry into the past, as if nobody had answered for that long."""
    async with db.session() as session:
        await session.execute(
            update(ConfirmationRecord)
            .where(ConfirmationRecord.confirmation_id == confirmation_id)
            .values(expires_at=datetime.now(UTC) - by)
        )


async def stored(db: DatabaseManager, confirmation_id: str) -> ConfirmationItem:
    """The confirmation as a fresh session sees it, that is, as it was really saved."""
    async with db.session() as session:
        item = await ConfirmationService(session).get_confirmation(confirmation_id)
    assert item is not None
    return item


async def expire(db: DatabaseManager, item: ConfirmationItem, by: timedelta = timedelta(seconds=5)) -> ConfirmationItem:
    """Let the confirmation run out of time and return it as the sweep hands it on."""
    await make_overdue(db, item.confirmation_id, by)
    async with db.session() as session:
        expired = await ConfirmationService(session).expire_overdue_confirmations()
    return next(e for e in expired if e.confirmation_id == item.confirmation_id)


async def task_status(task_id: str) -> str:
    loaded = await load_task(task_id)
    assert loaded is not None
    return loaded[1]


async def wait_for_the_jobs(rig: Rig) -> None:
    """The answer is acted on in the background; wait until that has happened."""
    await asyncio.gather(*rig.controller.confirmations._jobs)


@contextlib.asynccontextmanager
async def api(db: DatabaseManager, rig: Rig, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    """The real routes over the test database, acting through the rig's controller."""
    monkeypatch.setattr("mj.agent.controller._default_agent_controller", rig.controller)
    app = create_app()

    async def session_override():
        async with db.session() as s:
            yield s

    app.dependency_overrides[get_db_session] = session_override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"X-MJ-Token": app.state.token_manager.token}
    ) as client:
        yield client


@pytest.fixture
def confirmation_events() -> Iterator[list[dict[str, Any]]]:
    """Every confirmation event the UI would be sent."""
    seen: list[dict[str, Any]] = []

    async def listener(event: dict[str, Any]) -> None:
        seen.append(event)

    register_confirmation_listener(listener)
    yield seen
    unregister_confirmation_listener(listener)


# ==========================================
# Expiry is real
# ==========================================


@pytest.mark.asyncio
async def test_an_overdue_confirmation_is_marked_expired_and_the_mark_is_kept(
    db: DatabaseManager, confirmation_events: list[dict[str, Any]]
):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.pending(waiting)
        await make_overdue(db, item.confirmation_id)

        async with db.session() as session:
            expired = await ConfirmationService(session).expire_overdue_confirmations()

        assert [e.confirmation_id for e in expired] == [item.confirmation_id]
        after = await stored(db, item.confirmation_id)  # read back in another session: it really was saved
        assert after.status == ConfirmationStatus.EXPIRED
        assert after.resolved_by == "system_expiry" and after.resolved_at is not None
        resolved = [e for e in confirmation_events if e["type"] == "CONFIRMATION_RESOLVED"]
        assert [(e["confirmation_id"], e["status"]) for e in resolved] == [(item.confirmation_id, "EXPIRED")]


@pytest.mark.asyncio
async def test_a_confirmation_still_inside_its_window_is_left_alone(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.pending(waiting)

        async with db.session() as session:
            expired = await ConfirmationService(session).expire_overdue_confirmations()

        assert expired == []
        assert (await stored(db, item.confirmation_id)).status == ConfirmationStatus.PENDING


@pytest.mark.asyncio
async def test_an_answered_confirmation_is_never_expired(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        approved = await rig.approve(await rig.pending(waiting))
        await make_overdue(db, approved.confirmation_id)

        async with db.session() as session:
            expired = await ConfirmationService(session).expire_overdue_confirmations()

        assert expired == []
        assert (await stored(db, approved.confirmation_id)).status == ConfirmationStatus.APPROVED


@pytest.mark.asyncio
async def test_expiring_cannot_overwrite_an_answer_that_landed_a_moment_ago(db: DatabaseManager):
    """The sweep reads the pending rows, then marks them; someone may answer in between."""
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        approved = await rig.approve(await rig.pending(waiting))

        async with db.session() as session:
            repository = ConfirmationRepository(session)
            assert await repository.mark_expired_if_pending(approved.confirmation_id) is None
            assert await repository.mark_expired_if_pending("no_such_confirmation") is None

        assert (await stored(db, approved.confirmation_id)).status == ConfirmationStatus.APPROVED


@pytest.mark.asyncio
async def test_the_sweep_reads_only_pending_confirmations_that_have_an_expiry_oldest_first(db: DatabaseManager):
    async with Rig(db) as rig:
        items = []
        for name in ("1", "2", "3", "4"):
            _, waiting = await rig.ask([delete_step(f"C:/a/{name}.txt")])
            items.append(await rig.pending(waiting))
        first, answered, no_expiry, last = items
        await rig.approve(answered)
        async with db.session() as session:
            await session.execute(
                update(ConfirmationRecord)
                .where(ConfirmationRecord.confirmation_id == no_expiry.confirmation_id)
                .values(expires_at=None)
            )

        async with db.session() as session:
            rows = await ConfirmationRepository(session).list_pending_with_expiry()

        assert [row.confirmation_id for row in rows] == [first.confirmation_id, last.confirmation_id]


@pytest.mark.asyncio
async def test_the_pending_list_leaves_out_one_that_is_overdue_even_before_it_is_marked(db: DatabaseManager):
    async with Rig(db) as rig:
        _, live_wait = await rig.ask([delete_step("C:/a/live.txt")])
        _, old_wait = await rig.ask([delete_step("C:/a/old.txt")])
        live, old = await rig.pending(live_wait), await rig.pending(old_wait)
        await make_overdue(db, old.confirmation_id)

        async with db.session() as session:
            listed = await ConfirmationService(session).list_pending_confirmations()

        assert [i.confirmation_id for i in listed] == [live.confirmation_id]


@pytest.mark.asyncio
async def test_a_late_second_approve_does_not_turn_an_approved_confirmation_into_expired(db: DatabaseManager):
    """The expiry check came before the state check, so a second click after the window rewrote the answer."""
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        approved = await rig.approve(await rig.pending(waiting))
        await make_overdue(db, approved.confirmation_id)

        with pytest.raises(InvalidConfirmationStateError):
            async with db.session() as session:
                await ConfirmationService(session).approve_confirmation(approved.confirmation_id)

        assert (await stored(db, approved.confirmation_id)).status == ConfirmationStatus.APPROVED


@pytest.mark.asyncio
async def test_approving_an_overdue_confirmation_refuses_and_reports_it_expired(
    db: DatabaseManager, confirmation_events: list[dict[str, Any]]
):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        item = await rig.pending(waiting)
        await make_overdue(db, item.confirmation_id)

        with pytest.raises(ConfirmationExpiredError):
            async with db.session() as session:
                await ConfirmationService(session).approve_confirmation(item.confirmation_id)

        resolved = [e for e in confirmation_events if e["type"] == "CONFIRMATION_RESOLVED"]
        assert [e["status"] for e in resolved] == ["EXPIRED"]


# ==========================================
# The task that was waiting is let go
# ==========================================


@pytest.mark.asyncio
async def test_an_expired_confirmation_cancels_the_task_and_tells_the_screen_and_the_chat(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()

        assert await rig.controller.settle_confirmation(expired) is None

        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value
        assert rig.delete.executed == []
        cancelled = [e for e in rig.events if e["type"] == "AGENT_CANCELLED"]
        assert [(e["task_id"], e["reason"]) for e in cancelled] == [(task.task_id, "expired")]
        assert "Nobody answered in time" in rig.said()
        saved = [m for m in await rig.messages() if m.role == "assistant"]
        assert len(saved) == 1 and "Nobody answered in time" in saved[0].content


@pytest.mark.asyncio
async def test_an_expiry_found_long_afterwards_is_tidied_up_without_a_message(db: DatabaseManager):
    """The app was closed for hours; nobody wants a chat message about a question from yesterday."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting), by=timedelta(hours=3))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired)

        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value
        assert "AGENT_CANCELLED" in rig.types()  # a screen that is open still clears its card
        assert "TEXT_DELTA" not in rig.types()
        assert [m for m in await rig.messages() if m.role == "assistant"] == []


@pytest.mark.asyncio
async def test_a_person_who_tries_to_approve_late_is_told_however_old_the_question_is(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting), by=timedelta(hours=3))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired, announce=True)

        assert "Nobody answered in time" in rig.said()


@pytest.mark.asyncio
async def test_a_recent_expiry_can_be_kept_quiet_on_request(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired, announce=False)

        assert "AGENT_CANCELLED" in rig.types() and "TEXT_DELTA" not in rig.types()


@pytest.mark.asyncio
async def test_an_expiry_does_not_touch_a_task_that_already_finished(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        approved = await rig.approve(await rig.pending(waiting))
        await rig.controller.settle_confirmation(approved)
        assert await task_status(task.task_id) == TaskStatus.COMPLETED.value
        rig.events.clear()

        late = approved.model_copy(update={"status": ConfirmationStatus.EXPIRED})
        assert await rig.controller.settle_confirmation(late) is None

        assert await task_status(task.task_id) == TaskStatus.COMPLETED.value
        assert rig.events == []


@pytest.mark.asyncio
async def test_an_expiry_for_a_task_the_user_already_cancelled_says_nothing_more(db: DatabaseManager):
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting))
        await cancel_task(task.task_id)
        rig.events.clear()

        assert await rig.controller.settle_confirmation(expired) is None

        assert rig.events == []


@pytest.mark.asyncio
async def test_an_old_question_lapsing_does_not_cancel_a_task_waiting_on_a_newer_one(db: DatabaseManager):
    """Every step that needs confirmation raises a new question, so a resumed task can have an older one still open."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        older = await rig.pending(waiting)
        async with db.session() as session:
            newer = await ConfirmationService(session).request_confirmation(
                ConfirmationCreateRequest(
                    tool_name=older.tool_name,
                    title=older.title,
                    description=older.description,
                    target=older.target,
                    task_id=task.task_id,
                    step_id=older.step_id,
                )
            )
        lapsed = await expire(db, older)
        rig.events.clear()

        assert await rig.controller.settle_confirmation(lapsed) is None

        assert await task_status(task.task_id) == TaskStatus.AWAITING_CONFIRMATION.value
        assert rig.events == []

        # Once the newer question lapses too, nothing is waiting on the task any more.
        await rig.controller.settle_confirmation(await expire(db, newer))

        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value
        assert "AGENT_CANCELLED" in rig.types()


@pytest.mark.asyncio
async def test_a_question_is_never_another_open_question_to_itself(db: DatabaseManager):
    """The expiry may be handed on before the row's new status can be seen from another session."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        not_yet_marked = (await rig.pending(waiting)).model_copy(update={"status": ConfirmationStatus.EXPIRED})

        await rig.controller.settle_confirmation(not_yet_marked, announce=False)

        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value


@pytest.mark.asyncio
async def test_an_expired_confirmation_with_no_task_behind_it_is_a_quiet_no_op(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting))
        orphan = expired.model_copy(update={"task_id": None})
        unknown = expired.model_copy(update={"task_id": "task_that_never_was"})
        rig.events.clear()

        assert await rig.controller.settle_confirmation(orphan) is None
        assert await rig.controller.settle_confirmation(unknown) is None

        assert rig.events == []


# ==========================================
# The screen is told a declined task is over
# ==========================================


@pytest.mark.asyncio
async def test_declining_tells_the_screen_the_task_is_over_before_the_reply(db: DatabaseManager):
    """Without this the UI kept the "Running, step 1 of 1" card and the busy orb after a decline."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        declined = await rig.reject(await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(declined)

        types = rig.types()
        assert types.index("AGENT_CANCELLED") < types.index("RESPONSE_START")
        cancelled = next(e for e in rig.events if e["type"] == "AGENT_CANCELLED")
        assert cancelled["task_id"] == task.task_id and cancelled["reason"] == "declined"


@pytest.mark.asyncio
async def test_declining_leaves_a_task_that_already_finished_alone(db: DatabaseManager):
    """cancel_task overwrites whatever the status is, so a stale decline must not reach it."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([delete_step()])
        approved = await rig.approve(await rig.pending(waiting))
        await rig.controller.settle_confirmation(approved)
        rig.events.clear()

        stale_decline = approved.model_copy(update={"status": ConfirmationStatus.REJECTED})
        assert await rig.controller.settle_confirmation(stale_decline) is None

        assert await task_status(task.task_id) == TaskStatus.COMPLETED.value
        assert rig.events == []


# ==========================================
# Through the routes
# ==========================================


@pytest.mark.asyncio
async def test_the_pending_list_is_a_bare_list_of_live_ones_and_it_expires_the_rest(
    db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
):
    """The app reads the reply as a list; the old reading of it as {"confirmations": [...]} restored nothing."""
    async with Rig(db) as rig, api(db, rig, monkeypatch) as client:
        live_task, live_wait = await rig.ask([delete_step("C:/a/live.txt")])
        old_task, old_wait = await rig.ask([delete_step("C:/a/old.txt")])
        live, old = await rig.pending(live_wait), await rig.pending(old_wait)
        await make_overdue(db, old.confirmation_id, by=timedelta(minutes=3))

        response = await client.get("/confirmations/pending")

        assert response.status_code == 200
        body = response.json()
        assert isinstance(body, list)
        assert [c["confirmation_id"] for c in body] == [live.confirmation_id]
        assert body[0]["status"] == "PENDING" and body[0]["expires_at"]
        await wait_for_the_jobs(rig)
        assert (await stored(db, old.confirmation_id)).status == ConfirmationStatus.EXPIRED
        assert await task_status(old_task.task_id) == TaskStatus.CANCELLED.value
        assert await task_status(live_task.task_id) == TaskStatus.AWAITING_CONFIRMATION.value


@pytest.mark.asyncio
async def test_the_pending_list_is_empty_when_nothing_waits(db: DatabaseManager, monkeypatch: pytest.MonkeyPatch):
    async with Rig(db) as rig, api(db, rig, monkeypatch) as client:
        response = await client.get("/confirmations/pending")

        assert response.status_code == 200 and response.json() == []


@pytest.mark.asyncio
async def test_approving_too_late_is_refused_and_the_expiry_is_kept(
    db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
):
    """The 400 rolled the request's session back, and the EXPIRED mark with it: the row stayed PENDING for ever."""
    async with Rig(db) as rig, api(db, rig, monkeypatch) as client:
        task, waiting = await rig.ask([delete_step()])
        item = await rig.pending(waiting)
        await make_overdue(db, item.confirmation_id, by=timedelta(hours=2))
        rig.events.clear()

        response = await client.post(f"/confirmations/{item.confirmation_id}/approve")

        assert response.status_code == 400
        await wait_for_the_jobs(rig)
        assert (await stored(db, item.confirmation_id)).status == ConfirmationStatus.EXPIRED
        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value
        assert rig.delete.executed == []
        assert "AGENT_CANCELLED" in rig.types()
        assert "Nobody answered in time" in rig.said()  # they just tried to approve, so they are told


@pytest.mark.asyncio
async def test_answering_a_confirmation_that_already_expired_is_a_clear_error_not_a_second_reply(
    db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
):
    """A stale window is still open on screen when the sweep expires the confirmation; then the user clicks."""
    async with Rig(db) as rig, api(db, rig, monkeypatch) as client:
        task, waiting = await rig.ask([delete_step()])
        expired = await expire(db, await rig.pending(waiting))
        await rig.controller.settle_confirmation(expired)
        replies_before = len([e for e in rig.events if e["type"] == "RESPONSE_START"])

        approve = await client.post(f"/confirmations/{expired.confirmation_id}/approve")
        reject = await client.post(f"/confirmations/{expired.confirmation_id}/reject")

        assert approve.status_code == 400 and reject.status_code == 400
        await wait_for_the_jobs(rig)
        assert len([e for e in rig.events if e["type"] == "RESPONSE_START"]) == replies_before
        assert rig.delete.executed == []
        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value


# ==========================================
# What the expiry says, and when it is allowed to say it
# ==========================================

REFUSED_BY_THE_USER = re.compile(
    r"you (?:did ?n[o']t|did ?n[o']t ever|never|chose not to|decided not to|had not)\s+"
    r"(?:confirm|approve|accept|answer|respond|agree|do|want)"
    r"|you (?:declined|refused|rejected|cancelled|canceled|denied|ignored|said no|turned (?:it |this )?down)"
    r"|aapne (?:confirm|approve|accept|deny|denied|decline|declined|refuse|refused|reject|rejected|ignore|ignored|skip)"
    r"|aapne (?:nahi|nahin|na) (?:kiya|kari|karna|kare)"
    r"|aapki taraf se",
    re.IGNORECASE,
)
"""The words that make a timeout the user's decision. The report this file came from used one of them:
"kyunki aapne confirm nahi kiya" - a refusal the user never gave, over a timer they had never seen."""

BLAMED_SENTENCE = "Restart ka request aapke PC par run nahi hua kyunki aapne confirm nahi kiya."
"""The reply that was actually shown, verbatim, for a confirmation that had only run out of time."""


def model_settings() -> Settings:
    """Settings with the model path switched on, so a reply could be worded by one."""
    return Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://ai.test/v1",
        AI_MODEL="fake-model",
        AGENT_LLM_ROUTING="on",
    )


@pytest.mark.asyncio
async def test_an_expiry_is_never_worded_as_something_the_user_refused(db: DatabaseManager):
    """A model that would produce the blaming sentence is never asked, so it cannot produce it.

    The expiry used to go out as `problems`, which the model was asked to put into words under a turn that
    still ended in the user's own request for the action. It duly answered that request, inventing a refusal
    to explain why nothing had happened.
    """
    provider = FakeProvider(model_says(BLAMED_SENTENCE))
    async with Rig(db) as rig:
        rig.controller.llm_turns._provider_factory = lambda _settings: provider
        _, waiting = await rig.ask([delete_step()], text="mera pc restart kro")
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired, model_settings())

        said = rig.said()
        assert BLAMED_SENTENCE not in said, said
        assert not REFUSED_BY_THE_USER.search(said), said
        # What it says instead: the question ran out, and the user is told they can ask again.
        assert "Nobody answered in time" in said
        assert "ran out before anyone answered it" in said
        assert "nothing was declined or refused" in said
        assert "Ask me again" in said
        # And the reason it cannot: there is no model in this path to do the blaming.
        assert provider.requests == [], "the model was asked to word a timeout, so it can be asked to blame the user"


@pytest.mark.asyncio
async def test_an_expiry_names_the_request_it_is_about(db: DatabaseManager):
    """It is a message about one past request, arriving whenever the sweep reached it, so it says which."""
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()], text="mera pc restart kro")
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired)

        said = rig.said()
        assert "Background update about an earlier request" in said
        assert "mera pc restart kro" in said  # the user's own words, so a moved-on reader can place it
        assert "delete file" in said  # and which action of theirs it means


@pytest.mark.asyncio
async def test_a_voice_request_is_not_quoted_with_the_marker_that_marked_it(db: DatabaseManager):
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()], text="[voice] restart the pc")
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(expired)

        assert "Background update about an earlier request (restart the pc)." in rig.said()


@pytest.mark.asyncio
async def test_an_expiry_waits_for_a_turn_that_is_already_streaming(db: DatabaseManager):
    """It used to push its own RESPONSE_START, which the UI takes as the start of the answer being written:
    the notice landed in the middle of an unrelated question and read as the answer to it."""
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()], text="mera pc restart kro")
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()
        rig.controller._active_sessions.add(SESSION)  # a chat turn holds the session

        assert await rig.controller.settle_confirmation(expired) is None  # the sweep is not held up by it

        assert rig.types() == ["AGENT_CANCELLED"]  # the card is cleared, the words wait
        assert [m for m in await rig.messages() if m.role == "assistant"] == []

        rig.controller._active_sessions.discard(SESSION)  # the turn finishes
        await wait_for_the_jobs(rig)

        types = rig.types()
        assert types.index("RESPONSE_START") < types.index("TEXT_DELTA") < types.index("RESPONSE_COMPLETE")
        assert "Nobody answered in time" in rig.said()
        saved = [m for m in await rig.messages() if m.role == "assistant"]
        assert len(saved) == 1 and "Nothing" not in saved[0].content


@pytest.mark.asyncio
async def test_a_notice_is_still_saved_when_the_turn_it_waited_for_never_ends(
    db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
):
    """A wedged turn must not swallow the message: it goes to the conversation and stays off the live stream."""
    monkeypatch.setattr("mj.agent.confirmation_flow.NOTICE_GRACE_SECONDS", 0.05)
    monkeypatch.setattr("mj.agent.confirmation_flow.NOTICE_POLL_SECONDS", 0.01)
    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()], text="mera pc restart kro")
        expired = await expire(db, await rig.pending(waiting))
        rig.events.clear()
        rig.controller._active_sessions.add(SESSION)

        await rig.controller.settle_confirmation(expired)
        await wait_for_the_jobs(rig)

        assert "TEXT_DELTA" not in rig.types()
        saved = [m for m in await rig.messages() if m.role == "assistant"]
        assert len(saved) == 1 and "Nobody answered in time" in saved[0].content


# ==========================================
# What a timeout says
# ==========================================

BLAMED_TIMEOUT_SENTENCE = (
    "Delete nahi hua kyunki aapne bahut der laga di confirm karne mein, time khatam ho gaya."
)
"""The kind of sentence a model writes for a timeout: the report's NOT RUN steps against a request that is
still live, answered as though the user were the reason nothing happened. A limit MJ set for itself is not
the user's doing, so this must not be reachable at all."""


@pytest.mark.asyncio
async def test_a_timeout_is_never_worded_as_something_the_user_did(db: DatabaseManager):
    """A model that would blame the user for the timeout is never asked, so it cannot.

    The timeout is the engine's own limit: an approved run took longer than `AGENT_RUN_TIMEOUT_SECONDS`. The
    text went out as `problems`, which the model was asked to word under a turn that still ended in the user's
    request, so it invented a reason for the silence - and put it on the user.
    """
    provider = FakeProvider(model_says(BLAMED_TIMEOUT_SENTENCE))
    async with Rig(db) as rig:
        rig.controller.llm_turns._provider_factory = lambda _settings: provider
        _, waiting = await rig.ask([delete_step()], text="mera report delete kro")
        approved = await rig.approve(await rig.pending(waiting))
        rig.controller.confirmations._config = AgentPolicyConfig.model_construct(AGENT_RUN_TIMEOUT_SECONDS=0.2)
        rig.controller.loop.run_task = _never_finishes  # type: ignore[method-assign]
        rig.events.clear()

        result = await rig.controller.settle_confirmation(approved, model_settings())

        said = rig.said()
        assert result is not None and result.error == "AGENT_TIMEOUT"
        assert BLAMED_TIMEOUT_SENTENCE not in said, said
        assert not REFUSED_BY_THE_USER.search(said), said
        assert "to do with you" in said, said
        # What it says instead: the limit was MJ's own, and nothing was declined.
        assert "MJ's own limit" in said
        assert "Nothing was done" in said
        assert "nothing was declined or refused" in said
        # And the reason it cannot: there is no model in this path to do the blaming.
        assert provider.requests == [], "the model was asked to word a timeout, so it can be asked to blame the user"


async def _never_finishes(*args: Any, **kwargs: Any) -> AgentResult:
    """A run that outlasts any limit, as a wedged tool or a hung PC would."""
    await asyncio.sleep(30)
    raise AssertionError("should have timed out")


@pytest.mark.asyncio
async def test_a_timeout_says_how_far_the_run_got(db: DatabaseManager):
    """What was done before the limit is a fact the engine has; a timeout is not a reason to hide it."""
    async with Rig(db) as rig:
        task, waiting = await rig.ask([open_step(), delete_step()], text="notepad kholo aur report delete kro")
        assert len(rig.open.executed) == 1 and rig.delete.executed == []
        approved = await rig.approve(await rig.pending(waiting))

        async def runs_the_first_step_then_wedges(task: Any, state: Any, context: Any, approvals: Any) -> AgentResult:
            task.steps[0].status = TaskStepStatus.COMPLETED
            await asyncio.sleep(30)
            raise AssertionError("should have timed out")

        rig.controller.confirmations._config = AgentPolicyConfig.model_construct(AGENT_RUN_TIMEOUT_SECONDS=0.2)
        rig.controller.loop.run_task = runs_the_first_step_then_wedges  # type: ignore[method-assign]
        rig.events.clear()

        await rig.controller.settle_confirmation(approved, model_settings())

        said = rig.said()
        assert "It got as far as" in said, said
        assert "open application (query=notepad)" in said, said
        assert "the rest did not finish" in said, said
        # The step that had not run still had not run.
        assert rig.delete.executed == []
        assert await task_status(task.task_id) == TaskStatus.AWAITING_CONFIRMATION.value


@pytest.mark.asyncio
async def test_a_decline_is_still_worded_by_the_model_when_one_is_reachable(db: DatabaseManager):
    """A decline really is the user's decision, so the model may still put it in their language."""
    provider = FakeProvider(model_says("Theek hai, delete nahi kiya."))
    async with Rig(db) as rig:
        rig.controller.llm_turns._provider_factory = lambda _settings: provider
        _, waiting = await rig.ask([delete_step()])
        declined = await rig.reject(await rig.pending(waiting))
        rig.events.clear()

        await rig.controller.settle_confirmation(declined, model_settings())

        assert rig.said() == "Theek hai, delete nahi kiya."
        assert len(provider.requests) == 1


# ==========================================
# The sweeper
# ==========================================


@pytest.mark.asyncio
async def test_a_sweep_expires_what_is_overdue_and_lets_go_of_its_task(
    db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
):
    async with Rig(db) as rig:
        monkeypatch.setattr("mj.agent.controller._default_agent_controller", rig.controller)
        task, waiting = await rig.ask([delete_step()])
        item = await rig.pending(waiting)
        await make_overdue(db, item.confirmation_id)
        rig.events.clear()

        expired = await sweep_once()

        assert [e.confirmation_id for e in expired] == [item.confirmation_id]
        assert (await stored(db, item.confirmation_id)).status == ConfirmationStatus.EXPIRED
        assert await task_status(task.task_id) == TaskStatus.CANCELLED.value
        assert "AGENT_CANCELLED" in rig.types()
        assert rig.delete.executed == []


@pytest.mark.asyncio
async def test_a_sweep_with_nothing_overdue_leaves_the_agent_alone(db: DatabaseManager):
    async def settle(item: ConfirmationItem) -> None:
        raise AssertionError(f"nothing was overdue, yet {item.confirmation_id} was settled")

    async with Rig(db) as rig:
        _, waiting = await rig.ask([delete_step()])

        assert await sweep_once(settle=settle) == []

        item = await rig.pending(waiting)
        assert (await stored(db, item.confirmation_id)).status == ConfirmationStatus.PENDING


@pytest.mark.asyncio
async def test_one_task_that_cannot_be_let_go_does_not_stop_the_others(db: DatabaseManager):
    async with Rig(db) as rig:
        _, first_wait = await rig.ask([delete_step("C:/a/1.txt")])
        _, second_wait = await rig.ask([delete_step("C:/a/2.txt")])
        first, second = await rig.pending(first_wait), await rig.pending(second_wait)
        await make_overdue(db, first.confirmation_id)
        await make_overdue(db, second.confirmation_id)
        settled: list[str] = []

        async def settle(item: ConfirmationItem) -> None:
            settled.append(item.confirmation_id)
            if item.confirmation_id == first.confirmation_id:
                raise RuntimeError("could not reach the task store")

        expired = await sweep_once(settle=settle)

        assert sorted(settled) == sorted([first.confirmation_id, second.confirmation_id])
        assert len(expired) == 2
        assert (await stored(db, first.confirmation_id)).status == ConfirmationStatus.EXPIRED
        assert (await stored(db, second.confirmation_id)).status == ConfirmationStatus.EXPIRED


@pytest.mark.asyncio
async def test_the_sweeper_sweeps_at_once_then_keeps_going_even_after_a_failed_sweep(monkeypatch: pytest.MonkeyPatch):
    calls: list[float] = []

    async def flaky_sweep(**kwargs: Any) -> list[ConfirmationItem]:
        calls.append(time.monotonic())
        if len(calls) == 1:
            raise RuntimeError("the database was busy")
        return []

    monkeypatch.setattr("mj.confirmation.sweeper.sweep_once", flaky_sweep)
    sweeper = asyncio.create_task(run_confirmation_sweeper(0.01))
    try:
        deadline = time.monotonic() + 5
        while len(calls) < 3 and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert len(calls) >= 3  # the first one failed, and it went on
    finally:
        sweeper.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sweeper


@pytest.mark.asyncio
async def test_the_first_sweep_does_not_wait_for_the_interval(monkeypatch: pytest.MonkeyPatch):
    """It also tidies up what an earlier session left behind, so it must not wait 30 seconds after the start."""
    swept = asyncio.Event()

    async def sweep(**kwargs: Any) -> list[ConfirmationItem]:
        swept.set()
        return []

    monkeypatch.setattr("mj.confirmation.sweeper.sweep_once", sweep)
    sweeper = asyncio.create_task(run_confirmation_sweeper(3600))
    try:
        await asyncio.wait_for(swept.wait(), timeout=2)
    finally:
        sweeper.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sweeper


# ==========================================
# The engine runs it
# ==========================================


def test_the_sweep_interval_is_thirty_seconds_and_off_in_tests_unless_asked_for():
    assert Settings(APP_ENV="production").CONFIRMATION_SWEEP_SECONDS == 30.0
    assert Settings(APP_ENV="test").CONFIRMATION_SWEEP_SECONDS == 0
    assert Settings(APP_ENV="test", CONFIRMATION_SWEEP_SECONDS=5).CONFIRMATION_SWEEP_SECONDS == 5


def test_the_engine_starts_the_sweeper_and_stops_it_at_shutdown(
    monkeypatch: pytest.MonkeyPatch, test_settings: Settings
):
    started: list[float] = []
    stopped: list[bool] = []

    async def fake_sweeper(interval_seconds: float, **kwargs: Any) -> None:
        started.append(interval_seconds)
        try:
            await asyncio.sleep(3600)
        finally:
            stopped.append(True)

    monkeypatch.setattr("mj.main.run_confirmation_sweeper", fake_sweeper)
    app = create_app(test_settings.model_copy(update={"CONFIRMATION_SWEEP_SECONDS": 12.5}))

    with TestClient(app):
        sweeper = app.state.confirmation_sweeper
        assert started == [12.5]
        assert sweeper is not None and not sweeper.done()

    assert stopped == [True] and sweeper.done()


def test_with_the_sweep_switched_off_no_sweeper_is_started(test_settings: Settings):
    assert test_settings.CONFIRMATION_SWEEP_SECONDS == 0
    app = create_app(test_settings)

    with TestClient(app):
        assert app.state.confirmation_sweeper is None


def test_a_running_engine_expires_an_overdue_confirmation_by_itself(tmp_path: Any, monkeypatch: pytest.MonkeyPatch):
    """The real service, repository and database under the real lifespan; only the agent is a stand-in."""
    settled: list[tuple[str, ConfirmationStatus]] = []

    class StandInController:
        async def settle_confirmation(self, item: ConfirmationItem, settings: Any = None, **kwargs: Any) -> None:
            settled.append((item.confirmation_id, item.status))

    monkeypatch.setattr("mj.agent.controller.get_default_agent_controller", lambda: StandInController())
    db_file = tmp_path / "engine.db"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        AI_BASE_URL=None,
        AI_API_KEY=None,
        CONFIRMATION_SWEEP_SECONDS=0.05,
    )
    app = create_app(settings)
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")

    try:
        with TestClient(app):
            with Session(engine) as session:
                asked_yesterday = ConfirmationRecord(
                    tool_name="system.delete_file",
                    risk_level="HIGH",
                    title="Delete a file",
                    description="Delete report.txt",
                    target="report.txt",
                    arguments_summary_json={},
                    status="PENDING",
                    expires_at=datetime.now(UTC) - timedelta(minutes=10),
                    metadata_json={},
                )
                session.add(asked_yesterday)
                session.commit()
                confirmation_id = asked_yesterday.confirmation_id

            deadline = time.monotonic() + 10
            status = "PENDING"
            while status == "PENDING" and time.monotonic() < deadline:
                time.sleep(0.05)
                with Session(engine) as session:
                    status = session.scalar(
                        select(ConfirmationRecord.status).where(ConfirmationRecord.confirmation_id == confirmation_id)
                    )
            while not settled and time.monotonic() < deadline:
                time.sleep(0.05)

        assert status == "EXPIRED"
        assert settled == [(confirmation_id, ConfirmationStatus.EXPIRED)]
    finally:
        engine.dispose()
