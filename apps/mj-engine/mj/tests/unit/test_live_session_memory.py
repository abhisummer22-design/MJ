"""Unit tests for voice-mode long-term memory wiring in LiveVoiceSession.

Uses an isolated in-memory DatabaseManager injected directly (LiveVoiceSession accepts
one for exactly this reason) rather than the process-wide get_db_manager() singleton,
so these tests never touch real Gemini Live or share state with other tests.
"""

import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio

from mj.core.config import Settings
from mj.persistence.database import DatabaseManager
from mj.voice.live_session import LiveVoiceSession, _format_memory_block


def _fake_response(
    input_text: str | None = None,
    turn_complete: bool = False,
) -> SimpleNamespace:
    """Minimal stand-in for a google.genai Live response, covering only the attributes
    _drain() actually reads."""
    return SimpleNamespace(
        data=None,
        tool_call=None,
        tool_call_cancellation=None,
        server_content=SimpleNamespace(
            interrupted=False,
            output_transcription=None,
            input_transcription=SimpleNamespace(text=input_text) if input_text else None,
            turn_complete=turn_complete,
        ),
    )


class _FakeLiveSession:
    """Stand-in for the google.genai Live `session` object passed to _drain()."""

    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self._responses = responses

    async def receive(self):
        for response in self._responses:
            yield response


@pytest_asyncio.fixture
async def db_manager():
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    yield manager
    await manager.close()


@pytest.fixture
def voice_session(db_manager: DatabaseManager) -> LiveVoiceSession:
    return LiveVoiceSession(
        session_id="test-voice-session",
        settings=Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:"),
        db_manager=db_manager,
    )


def test_format_memory_block_empty():
    assert _format_memory_block([]) == ""


def test_format_memory_block_renders_facts():
    block = _format_memory_block([{"content": "Primary browser is Chrome."}, {"content": "User prefers Hindi."}])
    assert "Primary browser is Chrome." in block
    assert "User prefers Hindi." in block
    assert block.startswith(" Known facts about the user:")


@pytest.mark.asyncio
async def test_capture_memory_stores_explicit_statement(voice_session: LiveVoiceSession):
    """A 'remember that...' style utterance spoken via voice is actually persisted."""
    await voice_session._capture_memory("Remember that my primary browser is Chrome")

    context = await voice_session._fetch_memory_context()
    assert any("Chrome" in item["content"] for item in context)


@pytest.mark.asyncio
async def test_capture_memory_keeps_the_turn_before_for_a_request_on_its_own(voice_session: LiveVoiceSession):
    """'Mera naam Abhishek hai', then in the next turn just 'yaad rakhna': what was said before is kept."""
    await voice_session._capture_memory("Yaad rakhna", previous_text="Mera naam Abhishek hai")

    context = await voice_session._fetch_memory_context()
    assert any("Abhishek" in item["content"] for item in context)


@pytest.mark.asyncio
async def test_drain_hands_the_previous_turn_to_the_next_capture(voice_session: LiveVoiceSession, monkeypatch):
    captured: list[tuple[str, str | None]] = []

    async def record(text: str, previous_text: str | None = None) -> None:
        captured.append((text, previous_text))

    monkeypatch.setattr(voice_session, "_capture_memory", record)
    fake_session = _FakeLiveSession(
        [
            _fake_response(input_text="Mera naam Abhishek hai"),
            _fake_response(turn_complete=True),
            _fake_response(input_text="Yaad rakhna"),
            _fake_response(turn_complete=True),
        ]
    )

    drain_gen = voice_session._drain(fake_session)
    for _ in range(4):
        await drain_gen.__anext__()
    await drain_gen.aclose()

    assert voice_session._background_tasks
    await asyncio.wait(voice_session._background_tasks)
    assert captured == [("Mera naam Abhishek hai", None), ("Yaad rakhna", "Mera naam Abhishek hai")]


@pytest.mark.asyncio
async def test_capture_memory_ignores_casual_speech(voice_session: LiveVoiceSession):
    """Ordinary conversational speech with no memory cue is not stored."""
    await voice_session._capture_memory("Aaj mausam kaisa hai")

    context = await voice_session._fetch_memory_context()
    assert context == []


@pytest.mark.asyncio
async def test_fetch_memory_context_empty_when_nothing_remembered(voice_session: LiveVoiceSession):
    context = await voice_session._fetch_memory_context()
    assert context == []


@pytest.mark.asyncio
async def test_build_config_includes_fetched_memory(voice_session: LiveVoiceSession):
    """The session's system_instruction actually includes what was remembered."""
    await voice_session._capture_memory("Remember that I prefer Hinglish")

    memory_context = await voice_session._fetch_memory_context()
    config = voice_session._build_config(memory_context)

    assert "Hinglish" in config.system_instruction


@pytest.mark.asyncio
async def test_drain_captures_memory_on_turn_complete(voice_session: LiveVoiceSession):
    """Transcript fragments accumulate across a turn and flush as one utterance when
    turn_complete fires, without blocking delivery of the turn_complete event itself."""
    fake_session = _FakeLiveSession(
        [
            _fake_response(input_text="Remember that "),
            _fake_response(input_text="mera naam Abhishek hai"),
            _fake_response(turn_complete=True),
        ]
    )

    drain_gen = voice_session._drain(fake_session)
    events = []
    for _ in range(3):
        events.append(await drain_gen.__anext__())
    await drain_gen.aclose()

    assert [e.type for e in events] == ["transcript_user", "transcript_user", "turn_complete"]
    assert voice_session._pending_user_transcript == []

    # Storage runs in the background so it never delays turn_complete - wait for it here.
    assert voice_session._background_tasks
    await asyncio.wait(voice_session._background_tasks)

    context = await voice_session._fetch_memory_context()
    assert any("Abhishek" in item["content"] for item in context)
