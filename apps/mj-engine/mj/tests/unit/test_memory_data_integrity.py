"""Data-integrity tests for long-term memory: what gets kept, what gets reported, what gets audited.

Three defects are covered here, each proved against the behaviour that was there before:

1. A transient instruction ("play kro") followed by "yaad rakhna" was stored as a permanent FACT and
   then fed back into the system prompt on every later turn. The extractor asked the engine's own
   imperative vocabulary whether the pointed-at message was something to do rather than something to
   keep, and stored nothing when it was.
2. Both request handlers awaited the save and threw the result away, and on the websocket route the
   save shared a transaction with the user's own message, so a memory failure erased the user's turn.
3. A permanent memory delete left no trace of who did it or when.
"""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from unittest.mock import patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text

from mj.ai.base import AIRequest, AIResponse
from mj.core.config import Settings
from mj.domain.enums import MemoryCategory
from mj.main import create_app
from mj.memory import (
    MemoryCandidate,
    MemoryExtractor,
    MemoryManager,
    MemoryService,
    MemorySource,
    run_turn_memory,
)
from mj.persistence.database import DatabaseManager
from mj.persistence.models.memory_audit import (
    ACTION_DELETED,
    ACTION_FORGOTTEN,
    ACTION_SUPERSEDED,
    ACTOR_LOCAL_USER,
    ACTOR_MJ,
)
from mj.persistence.repositories.memory_audit_repository import MemoryAuditRepository

# ==========================================
# Shared fixtures
# ==========================================


@pytest_asyncio.fixture
async def test_db_manager():
    """An isolated in-memory database, schema and append-only triggers installed."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    yield manager
    await manager.close()


@pytest_asyncio.fixture
async def db_session(test_db_manager) -> AsyncIterator:
    async with test_db_manager.session() as session:
        yield session


def _settings(database_url: str) -> Settings:
    return Settings(
        APP_NAME="MJ-Memory-Integrity-Test",
        APP_ENV="test",
        DATABASE_URL=database_url,
        AI_BASE_URL="http://ai.local/v1",
        AI_MODEL="qwen3:14b",
    )


# What the user said, and then what they said next. The first is a thing to do this once; the second
# is a thing that stays true. Only the second is a memory.
TRANSIENT_INSTRUCTIONS = [
    "play kro",
    "open the notepad",
    "run the tests",
    "stop the music",
    "search for pdf files",
    "delete the old file",
    "kholo notepad",
    "start the server",
    "please play kro",
]

DURABLE_ASSERTIONS = [
    "my name is abhishek",
    "Mera naam Abhishek hai",
    "my dog's name is Bruno",
    "my locker code is 4321",
    "I have a meeting tomorrow at 5pm",
]

BARE_REQUESTS = ["Remember this", "yaad rakhna", "याद रखना", "Please remember that"]


# ==========================================
# 1. A request is not a fact
# ==========================================


@pytest.mark.parametrize("instruction", TRANSIENT_INSTRUCTIONS)
@pytest.mark.parametrize("request_text", BARE_REQUESTS)
def test_a_transient_instruction_asked_to_be_remembered_is_not_kept_as_a_fact(instruction, request_text):
    """The proven defect: 'play kro' then 'yaad rakhna' stored 'play kro' as a durable FACT.

    Anything over five characters that was not a question used to become a permanent memory, which
    prompt.py then describes to the model as something the user told it about themselves.
    """
    assert MemoryExtractor().extract_candidate(request_text, previous_text=instruction) is None


@pytest.mark.parametrize("assertion", DURABLE_ASSERTIONS)
@pytest.mark.parametrize("request_text", BARE_REQUESTS)
def test_a_genuine_assertion_asked_to_be_remembered_is_still_kept(assertion, request_text):
    """The other direction. Filtering instructions must not cost MJ a real memory."""
    candidate = MemoryExtractor().extract_candidate(request_text, previous_text=assertion)

    assert candidate is not None, f"{assertion!r} stopped being remembered"
    assert candidate.content == assertion
    assert candidate.category == MemoryCategory.FACT


@pytest.mark.asyncio
async def test_a_transient_instruction_reaches_no_row_in_the_database(db_session):
    record, status = await MemoryManager().process_explicit_memory(
        text="yaad rakhna",
        db=db_session,
        previous_text="play kro",
    )

    assert record is None
    assert status == "NO_MEMORY_INTENT"
    assert await MemoryService(db_session).list_memories() == []


@pytest.mark.asyncio
async def test_a_genuine_assertion_reaches_a_row_in_the_database(db_session):
    record, status = await MemoryManager().process_explicit_memory(
        text="yaad rakhna",
        db=db_session,
        previous_text="my name is abhishek",
    )

    assert status == "STORED"
    assert record is not None
    assert record.content == "my name is abhishek"
    assert (await MemoryService(db_session).list_memories())[0].id == record.id


@pytest.mark.asyncio
async def test_a_transient_instruction_is_never_handed_back_to_the_model(db_session):
    """The consequence that made this worth fixing: prompt.py describes stored memories to the model
    as facts and preferences the user previously told it, on every turn of every transport."""
    await MemoryManager().process_explicit_memory(
        text="yaad rakhna",
        db=db_session,
        previous_text="play kro",
    )

    assert await MemoryManager().get_memory_context(query="play kro", db=db_session) == []


@pytest.mark.parametrize(
    ("previous", "subject_key"),
    [
        ("my primary browser is chrome", "preferred_browser"),
        ("I prefer Hinglish", "preferred_language"),
        # Contains "kar", which the shared imperative vocabulary reads as a command. A named fact
        # must survive that, or the fix has quietly broken project memory.
        ("Main AIQA project par kaam kar raha hoon", "current_project"),
        ("AIQA ka main backend Python mein hai", "aiqa_backend"),
    ],
)
def test_a_named_fact_is_not_mistaken_for_an_instruction(previous, subject_key):
    """Patterns that name their own subject are exempt, which is why the check sits on the general
    statement path only."""
    candidate = MemoryExtractor().extract_candidate("yaad rakhna", previous_text=previous)

    assert candidate is not None
    assert candidate.subject_key == subject_key


@pytest.mark.parametrize("instruction", ["play kro", "open the notepad", "run the tests"])
def test_asking_to_remember_an_instruction_keeps_nothing(instruction):
    """The same rule on the path where the request and the text are in one message."""
    assert MemoryExtractor().extract_candidate(f"remember that {instruction}") is None


def test_a_request_the_user_quoted_still_something_asked_to_be_remembered():
    """...while a real fact quoted after a request is still kept."""
    candidate = MemoryExtractor().extract_candidate("remember that my name is abhishek")

    assert candidate is not None
    assert candidate.content == "my name is abhishek"


# ==========================================
# 2. The outcome of a save is not discarded
# ==========================================

# Every status MemoryService.remember can return, plus the one the manager returns when the
# extractor found nothing to keep.
ALL_OUTCOMES = [
    "STORED",
    "DEDUPLICATED",
    "NO_MEMORY_INTENT",
    "REJECTED_SENSITIVE_CREDENTIALS",
    "REJECTED_CASUAL_CHAT",
    "REJECTED_LOW_IMPORTANCE",
    "REJECTED_LOW_CONFIDENCE",
]


class _StubManager:
    """A memory manager that reports a fixed outcome, or blows up."""

    def __init__(self, status: str | None = None, error: Exception | None = None) -> None:
        self._status = status
        self._error = error

    async def process_explicit_memory(self, **kwargs):
        if self._error is not None:
            raise self._error
        return None, self._status

    async def get_memory_context(self, **kwargs):
        if self._error is not None:
            raise self._error
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ALL_OUTCOMES)
async def test_every_outcome_a_save_can_have_reaches_the_caller(db_session, monkeypatch, status):
    """All seven used to be returned into a variable nobody read. None of them is an error, including
    the rejections - refusing to keep a credential is memory working."""
    monkeypatch.setattr("mj.memory.capture.get_memory_manager", lambda: _StubManager(status=status))

    outcome, _context = await run_turn_memory(
        text="remember that something",
        previous_text=None,
        capture_enabled=True,
        db=db_session,
    )

    assert outcome.status == status
    assert outcome.failed is False
    assert outcome.error is None


@pytest.mark.asyncio
async def test_a_stored_memory_is_reported_with_the_id_that_was_written(db_session):
    outcome, _context = await run_turn_memory(
        text="remember that my name is abhishek",
        previous_text=None,
        capture_enabled=True,
        db=db_session,
    )

    assert outcome.status == "STORED"
    assert outcome.memory_id is not None
    assert outcome.failed is False
    assert await MemoryService(db_session).get(outcome.memory_id) is not None


@pytest.mark.asyncio
async def test_a_deduplicated_memory_is_reported_as_stored_not_as_an_error(db_session):
    """The same fact asked for twice is not a fault, and must not read like one."""
    first, _ = await run_turn_memory(
        text="remember that my name is abhishek", previous_text=None, capture_enabled=True, db=db_session
    )
    second, _ = await run_turn_memory(
        text="remember that my name is abhishek", previous_text=None, capture_enabled=True, db=db_session
    )

    assert first.status == "STORED"
    assert second.status == "DEDUPLICATED"
    assert second.failed is False
    assert len(await MemoryService(db_session).list_memories()) == 1


@pytest.mark.asyncio
async def test_a_broken_memory_store_is_reported_rather_than_swallowed(db_session, monkeypatch):
    """A save that raises is the one case a caller told nothing about will read as a working system."""
    monkeypatch.setattr(
        "mj.memory.capture.get_memory_manager",
        lambda: _StubManager(error=RuntimeError("database is locked")),
    )

    outcome, context = await run_turn_memory(
        text="remember that my name is abhishek",
        previous_text=None,
        capture_enabled=True,
        db=db_session,
    )

    assert outcome.failed is True
    assert outcome.status == "MEMORY_SAVE_FAILED"
    assert "database is locked" in outcome.error
    # The reply still goes out, just without memory behind it.
    assert context == []


@pytest.mark.asyncio
async def test_capture_being_switched_off_is_reported_too(db_session):
    outcome, _context = await run_turn_memory(
        text="remember that my name is abhishek",
        previous_text=None,
        capture_enabled=False,
        db=db_session,
    )

    assert outcome.status == "CAPTURE_DISABLED"
    assert outcome.failed is False


# ==========================================
# 2b. The websocket rollback: a memory failure cost the user their message
# ==========================================


@pytest.mark.asyncio
async def test_a_broken_memory_store_does_not_roll_back_the_users_own_message(
    test_db_manager,
    monkeypatch,
):
    """The second bug in the websocket handler.

    The save and the user's message insert shared one transaction under one `except Exception`, so
    anything raised by the save rolled the user's message back with it. Proved here at the
    transaction level: before the split this left no user message at all.
    """
    from mj.persistence.service import PersistenceService

    monkeypatch.setattr(
        "mj.memory.capture.get_memory_manager",
        lambda: _StubManager(error=RuntimeError("database is locked")),
    )

    async with test_db_manager.session() as db:
        service = PersistenceService(db)
        conversation = await service.resolve_active_conversation(session_id="integrity")
        await service.append_message(
            conversation_id=conversation.id,
            role="user",
            content="play kro",
            id="usr-integrity",
        )

    # Memory now runs in a session of its own, as the routes do.
    async with test_db_manager.session() as memory_db:
        outcome, _context = await run_turn_memory(
            text="yaad rakhna",
            previous_text="play kro",
            capture_enabled=True,
            db=memory_db,
        )
    assert outcome.failed is True

    async with test_db_manager.session() as db:
        service = PersistenceService(db)
        conversation = await service.resolve_active_conversation(session_id="integrity")
        history = await service.get_recent_conversation_history(conversation_id=conversation.id, limit=10)

    assert [row.content for row in history] == ["play kro"]


# ==========================================
# 3. Destructive memory operations leave a trail
# ==========================================


async def _store(db, content: str, normalized: str, **kwargs) -> str:
    record, status = await MemoryService(db).remember(
        MemoryCandidate(
            category=kwargs.pop("category", MemoryCategory.FACT),
            content=content,
            normalized_content=normalized,
            importance=kwargs.pop("importance", 0.8),
            source=kwargs.pop("source", MemorySource.USER_EXPLICIT),
            **kwargs,
        )
    )
    assert status == "STORED"
    return record.id


@pytest.mark.asyncio
async def test_a_permanent_delete_records_who_did_it_and_when(db_session):
    memory_id = await _store(db_session, "Primary browser is Chrome.", "primary browser chrome")

    assert await MemoryService(db_session).delete(memory_id) is True

    entries = await MemoryAuditRepository(db_session).get_for_memory(memory_id)
    assert len(entries) == 1
    assert entries[0].action == ACTION_DELETED
    assert entries[0].memory_id == memory_id
    assert entries[0].actor == ACTOR_LOCAL_USER
    assert entries[0].created_at is not None


@pytest.mark.asyncio
async def test_the_audit_record_keeps_the_content_that_was_deleted(db_session):
    """Without the snapshot the log would answer 'something was removed' and not 'what'."""
    memory_id = await _store(db_session, "play kro", "play kro")

    await MemoryService(db_session).delete(memory_id)

    entries = await MemoryAuditRepository(db_session).get_for_memory(memory_id)
    assert entries[0].snapshot_json["content"] == "play kro"
    assert entries[0].snapshot_json["importance"] == pytest.approx(0.8)


@pytest.mark.asyncio
async def test_forgetting_a_memory_is_recorded_too(db_session):
    memory_id = await _store(db_session, "Primary browser is Chrome.", "primary browser chrome")

    assert await MemoryService(db_session).forget(memory_id) is True

    entries = await MemoryAuditRepository(db_session).get_for_memory(memory_id)
    assert [entry.action for entry in entries] == [ACTION_FORGOTTEN]


@pytest.mark.asyncio
async def test_a_memory_replaced_by_a_newer_one_is_recorded(db_session):
    """A superseded value stops being something MJ uses with no other trace that it ever existed."""
    first = await _store(
        db_session,
        "Primary browser is Chrome.",
        "primary browser chrome",
        category=MemoryCategory.PREFERENCE,
        subject_key="preferred_browser",
    )

    await _store(
        db_session,
        "Primary browser is Edge.",
        "primary browser edge",
        category=MemoryCategory.PREFERENCE,
        subject_key="preferred_browser",
    )

    entries = await MemoryAuditRepository(db_session).get_for_memory(first)
    assert [entry.action for entry in entries] == [ACTION_SUPERSEDED]
    assert entries[0].actor == ACTOR_MJ
    assert entries[0].snapshot_json["content"] == "Primary browser is Chrome."


@pytest.mark.asyncio
async def test_deleting_a_memory_that_was_never_there_records_nothing(db_session):
    assert await MemoryService(db_session).delete("mem_does_not_exist") is False

    assert await MemoryAuditRepository(db_session).count_entries() == 0


@pytest.mark.asyncio
async def test_the_audit_log_refuses_to_be_deleted_from(db_session):
    """An audit record that can itself be silently removed is not an audit trail. This is enforced by
    the database, not by anyone remembering not to."""
    memory_id = await _store(db_session, "play kro", "play kro")
    await MemoryService(db_session).delete(memory_id)
    await db_session.commit()

    with pytest.raises(Exception, match="append-only"):
        await db_session.execute(text("DELETE FROM memory_audit_log"))
    await db_session.rollback()

    assert await MemoryAuditRepository(db_session).count_entries() == 1


@pytest.mark.asyncio
async def test_the_audit_log_refuses_to_be_rewritten(db_session):
    memory_id = await _store(db_session, "play kro", "play kro")
    await MemoryService(db_session).delete(memory_id)
    await db_session.commit()

    with pytest.raises(Exception, match="append-only"):
        await db_session.execute(text("UPDATE memory_audit_log SET actor = 'someone else'"))
    await db_session.rollback()

    entries = await MemoryAuditRepository(db_session).list_entries()
    assert entries[0].actor == ACTOR_LOCAL_USER


@pytest.mark.asyncio
async def test_the_trail_answers_the_question_the_deletion_left_unanswerable(db_session):
    """The exact shape of the anomaly that was found: two memories written, then hard-deleted, with
    nothing in the database saying who took them or when."""
    first = await _store(db_session, "play kro", "play kro")
    second = await _store(db_session, "my name is abhishek", "my name is abhishek")
    await MemoryService(db_session).delete(first)
    await MemoryService(db_session).delete(second)
    await db_session.commit()

    entries = await MemoryAuditRepository(db_session).list_entries()
    by_memory = {entry.memory_id: entry for entry in entries}

    assert set(by_memory) == {first, second}
    assert all(entry.action == ACTION_DELETED for entry in entries)
    assert all(entry.actor == ACTOR_LOCAL_USER for entry in entries)
    assert all(entry.created_at is not None for entry in entries)
    assert {by_memory[first].snapshot_json["content"], by_memory[second].snapshot_json["content"]} == {
        "play kro",
        "my name is abhishek",
    }
    # The memories themselves really are gone, which is what made this unanswerable before.
    assert await MemoryService(db_session).list_memories() == []


@pytest.mark.asyncio
async def test_a_removal_that_cannot_be_recorded_does_not_happen(db_session, monkeypatch):
    """Failing closed: if the trail cannot be written, the memory stays. The alternative is the
    untraceable deletion this log exists to prevent."""

    async def refuse(self, **kwargs):
        raise RuntimeError("audit log is unavailable")

    monkeypatch.setattr(MemoryAuditRepository, "record", refuse)
    memory_id = await _store(db_session, "play kro", "play kro")
    await db_session.commit()

    with pytest.raises(RuntimeError, match="audit log is unavailable"):
        await MemoryService(db_session).delete(memory_id)
    await db_session.rollback()

    assert await MemoryService(db_session).get(memory_id) is not None


# ==========================================
# 2c. The handlers themselves
# ==========================================


async def _mock_stream(request: AIRequest, **kwargs) -> AsyncIterator[str]:
    yield "Theek hai."


def _mock_generate(request: AIRequest, **kwargs) -> AIResponse:
    return AIResponse(content="Theek hai.", model="qwen3:14b", finish_reason="stop")


def _drain_to_completion(ws, request_id: str, timeout: float = 30.0) -> dict:
    """Read until the turn ends, and fail rather than block if it never does.

    `WebSocketTestSession.receive_json()` has no timeout and blocks forever on a socket the server
    has stopped writing to. A memory failure allowed to escape takes the whole turn down with it
    and no RESPONSE_COMPLETE is ever sent, so the read runs on its own thread and the test fails
    with a message instead of hanging.
    """
    outcome: dict[str, object] = {}

    def read() -> None:
        seen: list[str] = []
        try:
            for _ in range(40):
                message = ws.receive_json()
                seen.append(str(message.get("type")))
                if message.get("type") == "RESPONSE_COMPLETE" and message.get("request_id") == request_id:
                    outcome["message"] = message
                    return
            outcome["why"] = f"no RESPONSE_COMPLETE in {len(seen)} messages: {seen}"
        except Exception as exc:  # noqa: BLE001 - any socket failure is the same failure here
            outcome["why"] = repr(exc)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout)
    if "message" not in outcome:
        raise AssertionError(f"the turn never completed ({outcome.get('why', 'read timed out')})")
    return outcome["message"]  # type: ignore[return-value]


async def _stored_messages(database_url: str, session_id: str) -> list[tuple[str, str]]:
    """Read the conversation back through a fresh manager, after the app's client has closed."""
    from mj.persistence.service import PersistenceService

    manager = DatabaseManager(database_url=database_url)
    try:
        async with manager.session() as db:
            service = PersistenceService(db)
            conversation = await service.resolve_active_conversation(session_id=session_id)
            history = await service.get_recent_conversation_history(
                conversation_id=conversation.id, limit=50
            )
        return [(row.role, row.content) for row in history]
    finally:
        await manager.close()


def test_post_chat_reports_what_became_of_the_memory_it_tried_to_keep(tmp_path):
    """POST /chat awaited the save and dropped the result. The caller is now told."""
    app = create_app(settings=_settings(f"sqlite+aiosqlite:///{tmp_path / 'chat.db'}"))

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", side_effect=_mock_generate),
        TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client,
    ):
        first = client.post("/chat", json={"text": "my name is abhishek", "session_id": "integrity"})
        assert first.status_code == 200
        assert first.json()["memory"]["status"] == "NO_MEMORY_INTENT"

        second = client.post("/chat", json={"text": "yaad rakhna", "session_id": "integrity"})
        assert second.status_code == 200
        memory = second.json()["memory"]
        assert memory["status"] == "STORED"
        assert memory["memory_id"] is not None
        assert memory["error"] is None


def test_post_chat_survives_a_broken_memory_store_and_keeps_the_users_message(tmp_path, monkeypatch):
    """The same handler also rolled the user's own message back when memory raised, and answered
    with a 500 that said nothing about why."""
    app = create_app(settings=_settings(f"sqlite+aiosqlite:///{tmp_path / 'broken.db'}"))
    database_url = "sqlite+aiosqlite:///" + str(tmp_path / "broken.db")
    monkeypatch.setattr(
        "mj.memory.capture.get_memory_manager",
        lambda: _StubManager(error=RuntimeError("database is locked")),
    )

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", side_effect=_mock_generate),
        TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client,
    ):
        response = client.post("/chat", json={"text": "what can you do", "session_id": "integrity"})

    assert response.status_code == 200, "a broken memory store must not cost the user their turn"
    assert response.json()["memory"]["failed"] is True
    assert "database is locked" in response.json()["memory"]["error"]
    assert ("user", "what can you do") in _run_messages(database_url, "integrity")


def _run_messages(database_url: str, session_id: str) -> list[tuple[str, str]]:
    import asyncio

    return asyncio.run(_stored_messages(database_url, session_id))


def test_the_websocket_completion_carries_the_memory_outcome(tmp_path):
    app = create_app(settings=_settings(f"sqlite+aiosqlite:///{tmp_path / 'ws.db'}"))
    token = app.state.token_manager.token

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=_mock_stream),
        TestClient(app, headers={"X-MJ-Token": token}) as client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-memory",
                "session_id": "integrity-ws",
                "text": "remember that my name is abhishek",
            }
        )
        message = _drain_to_completion(ws, "req-memory")

    assert message["memory"]["status"] == "STORED"
    assert message["memory"]["memory_id"] is not None
    assert message["memory"]["error"] is None


def test_the_websocket_keeps_the_users_message_when_the_memory_store_is_broken(tmp_path, monkeypatch):
    """The reported bug, against the real handler.

    The save ran inside the transaction that persisted the user's message, under one
    `except Exception`, so a memory failure rolled the user's turn out of the conversation: the reply
    was written with no question above it and nothing anywhere said memory had failed.
    """
    app = create_app(settings=_settings(f"sqlite+aiosqlite:///{tmp_path / 'ws-broken.db'}"))
    database_url = "sqlite+aiosqlite:///" + str(tmp_path / "ws-broken.db")
    token = app.state.token_manager.token
    monkeypatch.setattr(
        "mj.memory.capture.get_memory_manager",
        lambda: _StubManager(error=RuntimeError("database is locked")),
    )

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=_mock_stream),
        TestClient(app, headers={"X-MJ-Token": token}) as client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        ws.send_json(
            {
                "type": "USER_INPUT",
                "request_id": "req-broken",
                "session_id": "integrity-ws",
                "text": "what can you do",
            }
        )
        message = _drain_to_completion(ws, "req-broken")

    assert message["memory"]["failed"] is True
    assert "database is locked" in message["memory"]["error"]
    assert ("user", "what can you do") in _run_messages(database_url, "integrity-ws")


def test_a_transient_instruction_survives_no_turn_end_to_end_over_http(tmp_path):
    """Defect 1 through the real request path, not just the extractor: 'play kro' then 'yaad rakhna'
    must leave no memory behind, while 'my name is abhishek' then 'yaad rakhna' must."""
    app = create_app(settings=_settings(f"sqlite+aiosqlite:///{tmp_path / 'instruction.db'}"))
    database_url = "sqlite+aiosqlite:///" + str(tmp_path / "instruction.db")

    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", side_effect=_mock_generate),
        TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client,
    ):
        client.post("/chat", json={"text": "play kro", "session_id": "integrity-e2e"})
        kept = client.post("/chat", json={"text": "yaad rakhna", "session_id": "integrity-e2e"})
        assert kept.json()["memory"]["status"] == "NO_MEMORY_INTENT"

        client.post("/chat", json={"text": "my name is abhishek", "session_id": "integrity-e2e"})
        stored = client.post("/chat", json={"text": "yaad rakhna", "session_id": "integrity-e2e"})
        assert stored.json()["memory"]["status"] == "STORED"

    import asyncio

    async def stored_contents() -> list[str]:
        manager = DatabaseManager(database_url=database_url)
        try:
            async with manager.session() as db:
                return [record.content for record in await MemoryService(db).list_memories()]
        finally:
            await manager.close()

    assert asyncio.run(stored_contents()) == ["my name is abhishek"]


@pytest.mark.asyncio
async def test_the_existing_delete_and_list_flows_are_unchanged_by_the_audit_trail(db_session):
    """Adding the trail must not change what the endpoints do."""
    memory_id = await _store(db_session, "Primary browser is Chrome.", "primary browser chrome")

    assert await MemoryService(db_session).list_memories() != []
    assert await MemoryService(db_session).delete(memory_id) is True
    assert await MemoryService(db_session).list_memories() == []
    # ...and the audit table is a separate concern, so it does not show up as a memory.
    assert await MemoryAuditRepository(db_session).get_for_memory(memory_id) != []

