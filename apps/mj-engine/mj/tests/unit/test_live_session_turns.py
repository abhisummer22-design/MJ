"""Unit tests for how the voice session hears the end of a turn, and how it reports Live being slow.

A real PC session logged transcripts that arrived 47 s and 64 s after the loud audio that had been sent, with the audio
path itself in perfect health: Live took a minute to decide the user had finished. So the pump now tells Live the
stream has paused once the user has gone quiet, and the log counts every wait from the user's own sound. Nothing here
touches the real Gemini Live.
"""

from time import perf_counter
from types import SimpleNamespace

import numpy as np
import pytest

from mj.core.config import Settings
from mj.preferences import UserPreferences
from mj.voice import live_session
from mj.voice.live_session import LiveVoiceSession

LOUD = np.full(500, 5000, dtype=np.int16).tobytes()  # far above TURN_SPEECH_PEAK
QUIET = np.zeros(500, dtype=np.int16).tobytes()


def _settings(**extra: object) -> Settings:
    return Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:", **extra)


@pytest.fixture
def voice_session() -> LiveVoiceSession:
    return LiveVoiceSession(session_id="turns-voice-session", settings=_settings())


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
    """Stand-in for the google.genai Live `session` object; remembers what was sent to it, in order."""

    def __init__(self, responses: list[SimpleNamespace] | None = None) -> None:
        self._responses = responses or []
        self.sent: list[str] = []

    async def receive(self):
        for response in self._responses:
            yield response

    async def send_realtime_input(self, audio: object = None, audio_stream_end: object = None) -> None:
        self.sent.append("audio_stream_end" if audio_stream_end else "audio")


async def _stream(chunks: list[bytes]):
    for chunk in chunks:
        yield chunk


def _pump_clock(monkeypatch: pytest.MonkeyPatch, chunk_times: list[float]) -> None:
    """The pump reads the clock once at the start and then twice per chunk (when it arrived, when it was handed on)."""
    readings = iter([chunk_times[0]] + [at for at in chunk_times for _ in range(2)])
    monkeypatch.setattr(live_session, "time", SimpleNamespace(perf_counter=lambda: next(readings)))


@pytest.mark.asyncio
async def test_the_stream_is_told_it_has_paused_once_the_speech_has_gone_quiet(voice_session, logged, monkeypatch):
    _pump_clock(monkeypatch, [0.0, 0.125, 0.25, 0.375, 0.5, 1.0, 1.25])
    session = _FakeLiveSession()

    await voice_session._pump_audio_in(session, _stream([LOUD] * 4 + [QUIET] * 3))

    # The last speech-like chunk was at 0.375; the seventh chunk, at 1.25, is the first 0.8 s or more after it.
    assert session.sent == ["audio"] * 7 + ["audio_stream_end"]
    assert ("VOICE_FLUSH", "quiet_ms=875") in logged
    assert voice_session._speech_ended_at == 0.375


@pytest.mark.asyncio
async def test_a_pause_between_two_words_does_not_end_the_speech(voice_session, logged, monkeypatch):
    # Words at 0 to 0.25 and at 0.625 to 0.75, with a quarter of a second of quiet in between.
    _pump_clock(monkeypatch, [0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 1.0, 1.5, 1.625])
    session = _FakeLiveSession()

    await voice_session._pump_audio_in(session, _stream([LOUD] * 3 + [QUIET] * 2 + [LOUD] * 2 + [QUIET] * 3))

    assert session.sent == ["audio"] * 10 + ["audio_stream_end"]  # one flush, after the second word
    assert voice_session._speech_ended_at == 0.75


@pytest.mark.asyncio
async def test_a_click_is_not_speech(voice_session, logged, monkeypatch):
    _pump_clock(monkeypatch, [0.0, 1.0, 2.0, 3.0])
    session = _FakeLiveSession()

    await voice_session._pump_audio_in(session, _stream([QUIET, LOUD, QUIET, QUIET]))

    assert session.sent == ["audio"] * 4
    assert voice_session._speech_ended_at is None
    assert not any(event == "VOICE_FLUSH" for event, _ in logged)


@pytest.mark.asyncio
async def test_nothing_is_sent_when_the_flush_is_switched_off_but_the_end_of_speech_is_still_noted(logged, monkeypatch):
    settings = _settings(VOICE_FLUSH_AFTER_SPEECH=False)
    voice_session = LiveVoiceSession(session_id="turns-voice-session", settings=settings)
    _pump_clock(monkeypatch, [0.0, 0.125, 0.25, 0.375, 0.5, 1.0, 1.25])
    session = _FakeLiveSession()

    await voice_session._pump_audio_in(session, _stream([LOUD] * 4 + [QUIET] * 3))

    assert session.sent == ["audio"] * 7
    assert voice_session._speech_ended_at == 0.375  # the log still counts every wait from here
    assert not any(event == "VOICE_FLUSH" for event, _ in logged)


@pytest.mark.asyncio
async def test_a_reply_is_timed_from_the_end_of_the_speech_and_not_only_from_lives_transcript(voice_session, logged):
    voice_session._speech_ended_at = perf_counter() - 30.0  # Live is answering 30 s after the user stopped
    heard = SimpleNamespace(
        interrupted=False,
        output_transcription=None,
        input_transcription=SimpleNamespace(text="latest model kaun sa hai"),
        turn_complete=False,
    )
    session = _FakeLiveSession([_response(server_content=heard), _response(data=b"\x01\x02")])

    drain = voice_session._drain(session)
    first = await drain.__anext__()
    second = await drain.__anext__()
    await drain.aclose()

    assert [first.type, second.type] == ["transcript_user", "audio"]
    by_event = dict(logged)
    assert by_event["VOICE_USER_SPEECH_LAG"].startswith("seconds_after_speech_end=30.")
    latency = by_event["VOICE_REPLY_LATENCY"]
    assert "seconds_after_last_user_speech=0." in latency  # counted from the transcript, the reply looks instant
    assert "seconds_after_speech_end=30." in latency  # counted from the user, it is not
    assert voice_session._speech_ended_at is None  # the next turn starts afresh


@pytest.mark.asyncio
async def test_what_lives_own_voice_detection_reports_is_logged(voice_session, logged):
    stopped = SimpleNamespace(voice_activity_type=SimpleNamespace(value="ACTIVITY_END"), audio_offset="12.5s")
    session = _FakeLiveSession([_response(voice_activity=stopped), _response(data=b"\x01")])

    drain = voice_session._drain(session)
    await drain.__anext__()
    await drain.aclose()

    assert ("VOICE_LIVE_VAD", "type=ACTIVITY_END audio_offset=12.5s") in logged


@pytest.mark.asyncio
async def test_the_voice_detection_line_says_how_far_into_the_session_it_came(voice_session, logged):
    voice_session._started_at = perf_counter() - 61.0
    started = SimpleNamespace(voice_activity_type=SimpleNamespace(value="ACTIVITY_START"), audio_offset="3.0s")
    session = _FakeLiveSession([_response(voice_activity=started), _response(data=b"\x01")])

    drain = voice_session._drain(session)
    await drain.__anext__()
    await drain.aclose()

    details = dict(logged)["VOICE_LIVE_VAD"]
    assert details.startswith("type=ACTIVITY_START audio_offset=3.0s session_seconds=61.")


@pytest.mark.asyncio
async def test_a_session_that_fails_is_written_to_the_session_log(logged, monkeypatch):
    class RefusingClient:
        def __init__(self, api_key: str) -> None:
            self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

        @staticmethod
        def _connect(model: str, config: object) -> None:
            raise RuntimeError("1011 None. Internal error occurred.")

    async def no_memory() -> list:
        return []

    async def default_preferences() -> UserPreferences:
        return UserPreferences()

    async def no_audio():
        for chunk in []:
            yield chunk

    monkeypatch.setattr(live_session.genai, "Client", RefusingClient)
    voice_session = LiveVoiceSession(session_id="turns-voice-session", settings=_settings(AI_GEMINI_API_KEY="test-key"))
    voice_session._fetch_memory_context = no_memory
    voice_session._fetch_preferences = default_preferences

    events = [event async for event in voice_session.run(no_audio())]

    assert [event.type for event in events] == ["error"]
    assert events[0].detail["message"] == "1011 None. Internal error occurred."
    failure = dict(logged)["VOICE_SESSION_FAILED"]
    assert "type=RuntimeError" in failure
    assert "1011 None. Internal error occurred." in failure
    assert "session_seconds=" in failure


def test_the_tuned_voice_model_is_used_unless_a_setting_names_another():
    default = LiveVoiceSession(session_id="s", settings=_settings())
    other = LiveVoiceSession(session_id="s", settings=_settings(AI_VOICE_MODEL="gemini-3.8-live"))
    blank = LiveVoiceSession(session_id="s", settings=_settings(AI_VOICE_MODEL="   "))

    assert default._model == live_session.VOICE_MODEL
    assert blank._model == live_session.VOICE_MODEL
    assert other._model == "gemini-3.8-live"
    # thinking_budget=0 was measured on the 2.5 model; a Gemini 3 Live model is not sent it.
    assert default._build_config().thinking_config.thinking_budget == 0
    assert other._build_config().thinking_config is None


def test_the_flush_is_on_by_default():
    assert _settings().VOICE_FLUSH_AFTER_SPEECH is True
