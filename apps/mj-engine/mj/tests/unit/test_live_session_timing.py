"""Unit tests for the timing the voice session writes to the session log.

These numbers are how a slow voice reply is told apart on the PC: a page that delivers its microphone late, a slow
hand-over to Live, a slow tool, or a slow model. Nothing here touches the real Gemini Live.
"""

from types import SimpleNamespace

import pytest

from mj.agent.models import AgentStatus
from mj.core.config import Settings
from mj.voice import live_session
from mj.voice.live_session import LiveVoiceSession


@pytest.fixture
def voice_session() -> LiveVoiceSession:
    return LiveVoiceSession(
        session_id="timing-voice-session",
        settings=Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:"),
    )


@pytest.fixture
def logged(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every (event, details) the voice session writes to the session log."""
    entries: list[tuple[str, str]] = []

    def record(session_id: str, event: str, details: str = "", **_: object) -> None:
        entries.append((event, details))

    monkeypatch.setattr(live_session, "log_session_activity", record)
    return entries


def _response(**fields: object) -> SimpleNamespace:
    """Minimal stand-in for a google.genai Live response, covering only what _drain() reads."""
    base: dict[str, object] = {"data": None, "tool_call": None, "tool_call_cancellation": None, "server_content": None}
    return SimpleNamespace(**{**base, **fields})


class _FakeLiveSession:
    """Stand-in for the google.genai Live `session` object."""

    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self._responses = responses
        self.tool_responses: list[object] = []

    async def receive(self):
        for response in self._responses:
            yield response

    async def send_tool_response(self, function_responses: object) -> None:
        self.tool_responses.append(function_responses)

    async def send_realtime_input(self, audio: object) -> None:
        pass


@pytest.mark.asyncio
async def test_a_tool_is_timed_and_so_is_the_reply_that_follows_it(voice_session, logged, monkeypatch):
    async def fake_execute(name, arguments, session_id, request_id):
        return SimpleNamespace(status=AgentStatus.COMPLETED, summary="Opened Notepad", error=None)

    monkeypatch.setattr(live_session, "execute_voice_tool_call", fake_execute)
    call = SimpleNamespace(id="call-1", name="system__open_application", args={"query": "notepad"})
    session = _FakeLiveSession(
        [
            _response(tool_call=SimpleNamespace(function_calls=[call])),
            _response(data=b"\x01\x02"),
        ]
    )

    drain = voice_session._drain(session)
    events = [await drain.__anext__() for _ in range(3)]
    await drain.aclose()

    assert [event.type for event in events] == ["tool_status", "tool_status", "audio"]
    assert session.tool_responses  # the answer went back to Live
    by_event = dict(logged)
    assert "seconds=" in by_event["VOICE_TOOL_RESULT"]
    assert "seconds_after_tool_response=" in by_event["VOICE_POST_TOOL_LATENCY"]


@pytest.mark.asyncio
async def test_the_size_of_the_conversation_is_logged_when_a_turn_completes(voice_session, logged):
    finished_turn = SimpleNamespace(
        interrupted=False, output_transcription=None, input_transcription=None, turn_complete=True
    )
    session = _FakeLiveSession(
        [_response(usage_metadata=SimpleNamespace(total_token_count=15234), server_content=finished_turn)]
    )

    drain = voice_session._drain(session)
    event = await drain.__anext__()
    await drain.aclose()

    assert event.type == "turn_complete"
    assert ("VOICE_TURN_TOKENS", "total=15234") in logged


@pytest.mark.asyncio
async def test_the_audio_rate_line_reports_the_gaps_and_send_times_of_its_own_window(voice_session, logged, monkeypatch):
    # The clock is read once at the start and then twice per chunk (when it arrived, when it was handed to Live):
    # three chunks, the last of which arrives 4 s after the one before and the slowest hand-over takes 0.5 s.
    clock = iter([0.0, 1.0, 1.25, 2.0, 2.5, 6.0, 6.25])
    monkeypatch.setattr(live_session, "time", SimpleNamespace(perf_counter=lambda: next(clock)))

    async def three_silent_chunks():
        for _ in range(3):
            yield b"\x00\x00" * 500

    await voice_session._pump_audio_in(_FakeLiveSession([]), three_silent_chunks())

    details = dict(logged)["VOICE_AUDIO_RATE"]
    assert "window_bytes_per_sec=480" in details  # 3000 bytes in 6.25 s
    assert "max_gap_ms=4000" in details
    assert "max_send_ms=500" in details
    assert "loud_chunks=0/3" in details
