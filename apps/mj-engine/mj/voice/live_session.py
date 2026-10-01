"""Wraps a Gemini Live bidirectional connection as an async event stream.

Tool calls Live decides to make are routed through mj.voice.tool_executor, which runs
them through the same PermissionEngine/confirmation pipeline as text chat - Live only ever
decides *which* tool to call, never whether it's allowed to run.

Barge-in (the user talking over MJ's own speech) is handled entirely by Live's own VAD:
`server_content.interrupted` is the signal, and the caller is expected to stop playback and
drop anything still queued when it sees an `interrupted` event - no client-side detection
needed for audio-vs-audio interruption. An interrupt also cancels any tool call that is in
flight at that moment: the audio stopping is the client half, and a tool that carried on after
"stop" is the engine half of the same gesture. Tool calls run as tasks precisely so that the
receive loop stays free to see that signal while one is running.

Config choices here (thinking_budget=0, a short system_instruction, model "-latest") are
not guesses - see docs/reports (or the session that built this) for the live A/B: they were
measured, not assumed. thinking_budget=0 and a short system_instruction together cut
per-turn latency roughly in half; -latest vs -preview-09-2025 measured identical.
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from google import genai
from google.genai import types

from mj.agent.models import AgentResult, AgentStatus
from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.core.session_logger import log_session_activity
from mj.persistence.database import DatabaseManager
from mj.preferences import ReplyLanguage, UserPreferences, load_preferences
from mj.tools.registry import get_default_tool_registry
from mj.voice.tool_bridge import build_function_declarations, gemini_name_to_mj
from mj.voice.tool_executor import execute_voice_tool_call

logger = get_logger("mj.voice.live_session")

VOICE_MODEL = "gemini-2.5-flash-native-audio-latest"
OUTPUT_SAMPLE_RATE_HZ = 24000
INPUT_SAMPLE_RATE_HZ = 16000

# 16-bit PCM peak above which a chunk is counted as carrying real sound rather than
# room noise. Ambient silence from a live mic typically peaks in the low hundreds;
# speech peaks in the thousands. Used only for diagnostic logging, never for gating.
SPEECH_PEAK_THRESHOLD = 500

# A chunk peaking above this is speech-like: room noise (peaks of a few hundred) and a click of the mouse or the
# keyboard stay under it, real speech through the browser's own gain control is well over it. A short run of such
# chunks means the user is talking; the flush below waits for the end of that run.
TURN_SPEECH_PEAK = 2000
SPEECH_OPEN_SCORE = 3
# How long after the last speech-like chunk the stream is told that it has paused (see _pump_audio_in).
FLUSH_QUIET_SECONDS = 0.8

# Kept short deliberately: a long system_instruction is paid as prefill cost on every
# turn (measured live, ~600ms difference vs a two-line instruction). Tool descriptions
# live in the function declarations themselves, not here.
SYSTEM_INSTRUCTION = (
    "Tum MJ ho, ek Hindi-English mix bolne wali Windows PC assistant. Chhote, natural "
    "jawab do - list ya markdown mat bolo. PC pe kuch karna ho to diya gaya tool use karo. "
    "Latest, naya, aaj, news, price, score jaisi badalne wali jaankari ya jo pakka na pata ho, uske liye "
    "pehle web__search chalao aur uske result se jawab do. "
    "Apna naam hamesha MJ hi batao, khud ko kisi aur company ya model ka mat batao; duniya ki jaankari "
    "mein doosre models ke naam lena theek hai."
)

# Unlike text chat's build_chat_messages(), Live's system_instruction is fixed for the
# whole connection - there is no per-turn hook to refresh it mid-session. So remembered
# facts are fetched once, before connecting, and appended as one short sentence: this
# still pays the same per-turn prefill cost that made SYSTEM_INSTRUCTION itself short by
# design, so it stays terse and capped to a handful of facts rather than a full block.
_MEMORY_CONTEXT_LIMIT = 5

VoiceEventType = Literal[
    "audio", "transcript_user", "transcript_assistant", "tool_status", "interrupted", "turn_complete", "error"
]


@dataclass
class VoiceEvent:
    type: VoiceEventType
    data: bytes | None = None
    text: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def _format_memory_block(memory_context: list[dict[str, Any]]) -> str:
    """Render remembered facts as one short, appendable sentence for SYSTEM_INSTRUCTION."""
    if not memory_context:
        return ""
    facts = "; ".join(item["content"] for item in memory_context)
    return f" Known facts about the user: {facts}."


def _format_language_block(language: ReplyLanguage) -> str:
    """Render the user's chosen reply language as one short instruction.

    'auto' adds nothing: the base instruction already tells MJ to speak the user's
    Hindi-English mix, and every extra sentence here is prefill cost on every turn.
    """
    if language == ReplyLanguage.AUTO:
        return ""
    spoken = {
        ReplyLanguage.HINGLISH: "Hinglish (Hindi-English mix)",
        ReplyLanguage.HINDI: "Hindi",
        ReplyLanguage.ENGLISH: "English",
    }[language]
    return f" Hamesha {spoken} mein jawab do."


def _tool_result_payload(result: Any) -> dict[str, Any]:
    """Translate an AgentResult into the plain dict Live expects as a function response."""
    if result.status == AgentStatus.COMPLETED:
        outcome = (getattr(result, "metadata", None) or {}).get("outcome")
        if outcome:
            # Without this Live only hears that a step finished, so it cannot say what a search or a reading found.
            return {
                "status": "success",
                "detail": (
                    "Done. Tell the user briefly what happened, and give any information they asked for "
                    "from result."
                ),
                "result": outcome,
            }
        return {"status": "success", "detail": result.summary}
    if result.status == AgentStatus.WAITING_CONFIRMATION:
        return {
            "status": "pending_confirmation",
            "detail": (
                "This action needs the user's explicit approval, which is now showing in the "
                "app. Tell the user to check it there - don't claim the action is done."
            ),
        }
    return {"status": "failed", "detail": result.summary or result.error or "Action did not complete."}


class LiveVoiceSession:
    """One Gemini Live connection for one MJ voice conversation."""

    def __init__(
        self,
        session_id: str,
        settings: Settings | None = None,
        db_manager: DatabaseManager | None = None,
    ) -> None:
        self.session_id = session_id
        self._settings = settings or get_settings()
        self._db_manager = db_manager
        self._request_counter = 0
        self._last_user_speech_at: float | None = None
        self._pending_user_transcript: list[str] = []
        # What the user said in the turn before, so that a "remember this" with nothing else in it keeps that.
        self._previous_user_turn: str | None = None
        self._background_tasks: set[asyncio.Task[None]] = set()
        # When the last tool answer went back to Live: the next audio after it is the reply to that tool.
        self._tool_response_sent_at: float | None = None
        # Tokens Live last reported for the whole conversation (tool declarations plus everything said so far). The
        # context a turn is answered from grows with the conversation, so this is logged with each finished turn.
        self._last_total_tokens: int | None = None
        # Voice model: AI_VOICE_MODEL when it is set, else VOICE_MODEL. A Gemini 3 Live model takes no thinking_config.
        self._model = (getattr(self._settings, "AI_VOICE_MODEL", None) or "").strip() or VOICE_MODEL
        # When run() began, for "how far into the session" in the log.
        self._started_at: float | None = None
        # When the user last stopped making speech-like sound, as the audio pump hears it (the time of the last such
        # chunk), until the first reply audio comes. Everything Live takes to answer is measured from here, because
        # Live's own transcript of the speech can itself arrive late, which measuring from it would hide.
        self._speech_ended_at: float | None = None
        self._speech_lag_logged = False

    def _next_request_id(self) -> str:
        self._request_counter += 1
        return f"voice-{self.session_id}-{self._request_counter}"

    def _get_db_manager(self) -> DatabaseManager:
        if self._db_manager is None:
            from mj.persistence.database import get_db_manager

            self._db_manager = get_db_manager(self._settings)
        return self._db_manager

    def _run_in_background(self, coro: Any) -> None:
        """Fire-and-forget a coroutine, keeping a reference so it isn't garbage
        collected mid-flight, and tracked so run() can wait for it on shutdown."""
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _fetch_memory_context(self) -> list[dict[str, Any]]:
        """Fetch a short list of known facts to bake into this session's system
        instruction. Best-effort: a failure here must not block the voice session."""
        try:
            from mj.memory.manager import get_memory_manager

            async with self._get_db_manager().session() as db:
                return await get_memory_manager().get_memory_context(query="", db=db, limit=_MEMORY_CONTEXT_LIMIT)
        except Exception as exc:
            # Also to the session log: logger output goes to stdout, which the desktop
            # app discards, so a stdout-only warning is invisible in the only place a
            # real microphone exists.
            self._log_timing("VOICE_MEMORY_ERROR", f"phase=fetch error={exc!r}")
            logger.warning("Failed to fetch memory context for voice session", exc_info=True)
            return []

    async def _fetch_preferences(self) -> UserPreferences:
        """Load the user's preferences for this session, falling back to defaults."""
        try:
            async with self._get_db_manager().session() as db:
                return await load_preferences(db)
        except Exception as exc:
            self._log_timing("VOICE_PREFERENCES_ERROR", f"error={exc!r}")
            logger.warning("Failed to load preferences for voice session", exc_info=True)
            return UserPreferences()

    async def _capture_memory(self, text: str, previous_text: str | None = None) -> None:
        """Store an explicit memory statement from a completed user turn, if any.

        Runs in the background (see _run_in_background) - this only affects future
        turns/sessions, so it must never add latency to the current reply.
        """
        try:
            from mj.memory.manager import get_memory_manager

            async with self._get_db_manager().session() as db:
                if not (await load_preferences(db)).memory_capture_enabled:
                    return
                await get_memory_manager().process_explicit_memory(text=text, db=db, previous_text=previous_text)
        except Exception as exc:
            self._log_timing("VOICE_MEMORY_ERROR", f"phase=capture error={exc!r}")
            logger.warning("Failed to process voice memory candidate", exc_info=True)

    def _log_timing(self, event: str, details: str) -> None:
        """Timing goes to the session log file, not stdout.

        The desktop app spawns the engine with stdout discarded (see engine.rs), so
        anything logged there is invisible in the only environment where a real
        microphone exists - which is exactly where these numbers are needed.
        """
        log_session_activity(session_id=self.session_id, event=event, details=details)

    def _log_live_vad(self, response: Any) -> None:
        """Log what Live's own voice activity detection reports, when it reports anything.

        Where in the audio Live heard speech start and stop, written next to how far into the session it said so: the
        difference between the two is how far behind real time Live is listening.
        """
        for name, kind_field in (
            ("voice_activity", "voice_activity_type"),
            ("voice_activity_detection_signal", "vad_signal_type"),
        ):
            signal = getattr(response, name, None)
            kind = getattr(signal, kind_field, None) if signal is not None else None
            if kind is None:
                continue
            since = (
                f" session_seconds={time.perf_counter() - self._started_at:.1f}" if self._started_at is not None else ""
            )
            self._log_timing(
                "VOICE_LIVE_VAD",
                f"type={getattr(kind, 'value', kind)} audio_offset={getattr(signal, 'audio_offset', None)}{since}",
            )

    def _build_config(
        self,
        memory_context: list[dict[str, Any]] | None = None,
        preferences: UserPreferences | None = None,
    ) -> types.LiveConnectConfig:
        declarations = build_function_declarations(get_default_tool_registry())
        prefs = preferences or UserPreferences()
        # thinking_budget=0 is measured on the 2.5 native audio model; a Gemini 3 Live model does not take it.
        thinking: dict[str, Any] = {}
        if not self._model.startswith("gemini-3"):
            thinking["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=prefs.voice_name.value)
                )
            ),
            system_instruction=(
                SYSTEM_INSTRUCTION
                + _format_language_block(prefs.reply_language)
                + _format_memory_block(memory_context or [])
            ),
            tools=[types.Tool(function_declarations=declarations)],
            **thinking,
            output_audio_transcription=types.AudioTranscriptionConfig(),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            # Real production logs (VOICE_REPLY_LATENCY) showed a 2.5-2.7s median from last
            # heard speech to first reply audio - most of that is Live's own default
            # end-of-speech confirmation wait before it starts responding. Shortening it
            # trades a little more sensitivity to mid-sentence pauses for less waiting once
            # the user is actually done. An earlier synthetic test of this same knob was
            # inconclusive (too few samples, too noisy) - this is a real, measured retry
            # against the same production logging, not a repeat of that guess.
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    silence_duration_ms=200,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                )
            ),
        )

    async def run(self, incoming_audio: AsyncIterator[bytes]) -> AsyncIterator[VoiceEvent]:
        """Open the Live connection; yield events until `incoming_audio` is exhausted."""
        api_key = self._settings.AI_GEMINI_API_KEY
        if not api_key or not api_key.strip():
            yield VoiceEvent(
                type="error",
                detail={"code": "VOICE_NOT_CONFIGURED", "message": "Gemini API key is not configured."},
            )
            return

        client = genai.Client(api_key=api_key)
        memory_context = await self._fetch_memory_context()
        preferences = await self._fetch_preferences()
        config = self._build_config(memory_context, preferences)
        started_at = time.perf_counter()
        self._started_at = started_at

        try:
            async with client.aio.live.connect(model=self._model, config=config) as session:
                pump_task = asyncio.create_task(self._pump_audio_in(session, incoming_audio))
                drain_gen = self._drain(session)
                try:
                    async for event in self._drain_until_pump_ends(pump_task, drain_gen):
                        yield event
                finally:
                    pump_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await pump_task
                    await drain_gen.aclose()
                    if self._background_tasks:
                        await asyncio.wait(self._background_tasks, timeout=5.0)
        except Exception as exc:
            logger.exception("Live voice session failed")
            # Also to the session log: the line above goes to stdout, which the desktop app discards, and this is the
            # only place to see when a session died and how much of a conversation it had carried.
            self._log_timing(
                "VOICE_SESSION_FAILED",
                f"type={type(exc).__name__} message={str(exc)!r} "
                f"session_seconds={time.perf_counter() - started_at:.1f} tokens={self._last_total_tokens}",
            )
            yield VoiceEvent(type="error", detail={"code": "VOICE_SESSION_FAILED", "message": str(exc)})

    async def _drain_until_pump_ends(
        self, pump_task: asyncio.Task[None], drain_gen: AsyncIterator[VoiceEvent]
    ) -> AsyncIterator[VoiceEvent]:
        """Race the next Live event against the mic stream ending.

        `_drain` alone loops on `session.receive()` forever - nothing about it notices
        when the caller's audio source (the client's WebSocket) has gone away. Without
        this, a disconnected client would leave its Gemini Live connection open and its
        coroutine parked indefinitely, one per dropped connection.
        """
        next_event: asyncio.Task[VoiceEvent] | None = None
        try:
            while True:
                if next_event is None:
                    next_event = asyncio.ensure_future(drain_gen.__anext__())
                done, _ = await asyncio.wait({pump_task, next_event}, return_when=asyncio.FIRST_COMPLETED)

                if next_event in done:
                    try:
                        yield next_event.result()
                    except StopAsyncIteration:
                        return
                    next_event = None
                    continue

                if pump_task in done:
                    # Mic stream ended (client disconnected) - stop waiting on Live too.
                    return
        finally:
            if next_event is not None and not next_event.done():
                next_event.cancel()
                # aclose() below requires the generator to be fully idle - an in-flight
                # __anext__() still counts as "running" even after cancel() is requested,
                # not once it's actually finished unwinding.
                with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                    await next_event

    async def _pump_audio_in(self, session: Any, incoming_audio: AsyncIterator[bytes]) -> None:
        # Audio-rate accounting: if the client ever streams slower than real time, Live's
        # VAD needs proportionally longer wall-clock to hear its silence window, which
        # looks to the user like the assistant simply taking forever to answer.
        #
        # Peak level is logged alongside it because byte rate alone cannot tell a live
        # mic apart from a muted one - digital silence streams at exactly the same rate.
        # A real report of "I spoke and nothing happened" is only diagnosable with this:
        # a silent window means the audio never carried speech, a loud one means it did
        # and Live's VAD missed it.
        started_at = time.perf_counter()
        total_bytes = 0
        last_report_at = started_at
        window_peak = 0
        window_chunks = 0
        loud_chunks = 0
        window_bytes = 0
        # How far apart the chunks arrived and how long handing one to Live took, worst case in this window. A page
        # that is busy delivers its microphone late and in bursts (one big gap, then a run of tiny ones); a slow
        # hand-over to Live shows as a big send time. Either makes the end of a sentence reach Live late, and the
        # longer the sentence, the more of it is late - which is what a long voice note looks like from outside.
        last_arrival_at: float | None = None
        window_max_gap = 0.0
        window_max_send = 0.0

        # The pump also listens for the end of the user's speech, so that it can say so to Live. Live decides for
        # itself when a turn is over (its VAD), and on a real PC that decision has been seen to come a minute after
        # the words (a session whose transcripts arrived 47 s and then 64 s after the loud audio that had been sent,
        # with the audio path itself in perfect health). `speech_score` rises with each speech-like chunk and falls
        # with each quiet one, so a click is not speech and a pause between two words does not end it.
        speech_score = 0
        speech_open = False
        last_speech_at: float | None = None
        flush_enabled = bool(getattr(self._settings, "VOICE_FLUSH_AFTER_SPEECH", True))

        async for chunk in incoming_audio:
            arrived_at = time.perf_counter()
            if last_arrival_at is not None:
                window_max_gap = max(window_max_gap, arrived_at - last_arrival_at)
            last_arrival_at = arrived_at
            total_bytes += len(chunk)
            window_bytes += len(chunk)

            samples = np.frombuffer(chunk, dtype=np.int16)
            if samples.size:
                peak = int(np.abs(samples).max())
                window_peak = max(window_peak, peak)
                window_chunks += 1
                if peak >= SPEECH_PEAK_THRESHOLD:
                    loud_chunks += 1
                if peak >= TURN_SPEECH_PEAK:
                    speech_score = min(speech_score + 1, 8)
                    last_speech_at = arrived_at
                    if speech_score >= SPEECH_OPEN_SCORE:
                        speech_open = True
                else:
                    speech_score = max(speech_score - 1, 0)

            await session.send_realtime_input(
                audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE_HZ}")
            )

            now = time.perf_counter()
            window_max_send = max(window_max_send, now - arrived_at)
            if speech_open and last_speech_at is not None and now - last_speech_at >= FLUSH_QUIET_SECONDS:
                speech_open = False
                speech_score = 0
                # From here on, how long Live takes to answer is counted from the last speech-like sound.
                self._speech_ended_at = last_speech_at
                self._speech_lag_logged = False
                if flush_enabled:
                    # "The audio stream has paused": Live answers what it has instead of waiting for its own decision
                    # that the turn is over. The stream simply carries on afterwards, which reopens it.
                    await session.send_realtime_input(audio_stream_end=True)
                    self._log_timing("VOICE_FLUSH", f"quiet_ms={int((now - last_speech_at) * 1000)}")
            if now - last_report_at >= 5.0:
                elapsed = now - started_at
                window_seconds = now - last_report_at
                expected = INPUT_SAMPLE_RATE_HZ * 2  # 16-bit mono
                # bytes_per_sec is the average since the session began; window_bytes_per_sec is only these last
                # seconds, so a stall in the middle of a long sentence is not averaged away.
                self._log_timing(
                    "VOICE_AUDIO_RATE",
                    f"bytes_per_sec={int(total_bytes / elapsed)} expected={expected} "
                    f"elapsed_s={elapsed:.1f} peak={window_peak} loud_chunks={loud_chunks}/{window_chunks} "
                    f"window_bytes_per_sec={int(window_bytes / window_seconds)} "
                    f"max_gap_ms={int(window_max_gap * 1000)} max_send_ms={int(window_max_send * 1000)}",
                )
                last_report_at = now
                window_peak = 0
                window_chunks = 0
                loud_chunks = 0
                window_bytes = 0
                window_max_gap = 0.0
                window_max_send = 0.0

    async def _drain(self, session: Any) -> AsyncIterator[VoiceEvent]:
        """Everything Live sends, as events - with tool calls running as cancellable tasks.

        A tool call used to be awaited inline, in the middle of this loop. Nothing was reading
        `session.receive()` for the whole of that window, so a user who interrupted while a tool
        was running had only their audio stopped: the tool itself ran to completion and its
        result was still handed back to Live. Both text entry points already run the identical
        call as a task that the interrupt path can cancel; this is the same shape, and the
        interruption arrives as the `interrupted` event below.
        """
        # One task per function call still in flight, so an interrupt can cancel the ones it
        # lands during. The receive loop keeps running while they do, which is what it could not
        # do before - that is the whole fix.
        in_flight: dict[str, asyncio.Task[Any]] = {}
        # Per call id, what to report and answer Live with once its task finishes.
        calls: dict[str, tuple[Any, str, float]] = {}
        try:
            async for response in self._drain_receiving(session, in_flight, calls):
                yield response
        finally:
            # The connection going away must not leave a tool running on the user's PC after it:
            # anything still in flight is cancelled here for the same reason an interrupt cancels
            # it. Awaited so the cancellation is delivered before the session is torn down.
            outstanding = list(in_flight.values())
            for task in outstanding:
                task.cancel()
            for task in outstanding:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            in_flight.clear()
            calls.clear()

    async def _report_finished_tools(
        self,
        session: Any,
        in_flight: dict[str, asyncio.Task[Any]],
        calls: dict[str, tuple[Any, str, float]],
    ) -> AsyncIterator[VoiceEvent]:
        """Report and answer Live with every tool call that has finished, and yield their status.

        Also reports the two ways a call can end without a result: cancelled by an interrupt
        (nothing is sent back - the user has taken the turn), and raised (reported as a failed
        action, so a broken tool does not take the whole voice session down with it).
        """
        for call_id, task in list(in_flight.items()):
            if not task.done():
                continue
            del in_flight[call_id]
            fc, mj_name, tool_started_at = calls.pop(call_id)
            tool_seconds = time.perf_counter() - tool_started_at
            if task.cancelled():
                # Interrupted while it ran. No result goes to Live: the user has taken the turn
                # back, so an answer for work they just cancelled is not wanted - and cancelling
                # is what stopped the work, not suppressing its report. The status event still
                # goes to the client, or its panel would sit on "Running" for a tool that is
                # never going to report anything.
                self._log_timing("VOICE_TOOL_CANCELLED", f"tool={mj_name} seconds={tool_seconds:.2f}")
                yield VoiceEvent(
                    type="tool_status",
                    detail={"phase": "finished", "tool": mj_name, "status": "CANCELLED", "summary": "Stopped."},
                )
                continue
            failure = task.exception()
            if failure is not None:
                logger.warning("Voice tool %s failed", mj_name, exc_info=failure)
                self._log_timing(
                    "VOICE_TOOL_ERROR", f"tool={mj_name} error={failure!r} seconds={tool_seconds:.2f}"
                )
                result = AgentResult(
                    status=AgentStatus.FAILED,
                    summary="The action could not be completed.",
                    error=str(failure),
                )
            else:
                result = task.result()
            self._log_timing(
                "VOICE_TOOL_RESULT",
                f"tool={mj_name} status={result.status.value} summary={result.summary!r} seconds={tool_seconds:.2f}",
            )
            yield VoiceEvent(
                type="tool_status",
                detail={
                    "phase": "finished",
                    "tool": mj_name,
                    "status": result.status.value,
                    "summary": result.summary,
                },
            )
            await session.send_tool_response(
                function_responses=[types.FunctionResponse(id=fc.id, name=fc.name, response=_tool_result_payload(result))]
            )
            self._tool_response_sent_at = time.perf_counter()

    async def _drain_receiving(
        self,
        session: Any,
        in_flight: dict[str, asyncio.Task[Any]],
        calls: dict[str, tuple[Any, str, float]],
    ) -> AsyncIterator[VoiceEvent]:
        """The receive loop, now driven explicitly so a finished tool can wake it.

        `session.receive()` is an async generator, and `async for` over it can only be woken by
        the next message from Live. A tool call usually finishes while Live sends nothing at all -
        it is waiting to be given the answer - so the wait for the next message is raced against
        the running tools instead.

        One generator per turn, as the `async for` this replaced had: it ends when a turn
        completes, and the outer loop opens the next one. Only one `__anext__` is ever outstanding
        on it, so this stays a single reader of the socket - calling `receive()` again for a fresh
        reader would replay the turn rather than continue it.
        """
        while True:
            incoming = session.receive()
            next_message: asyncio.Task[Any] | None = None
            while True:
                if next_message is None:
                    next_message = asyncio.ensure_future(incoming.__anext__())
                done, _ = await asyncio.wait(
                    {next_message, *in_flight.values()}, return_when=asyncio.FIRST_COMPLETED
                )
                # A tool that finished while nothing else arrived still has to be reported, and
                # `next_message` is deliberately left running for the next round instead of being
                # cancelled: it is this turn's single reader of the socket.
                async for event in self._report_finished_tools(session, in_flight, calls):
                    yield event
                if next_message not in done:
                    continue
                try:
                    response = next_message.result()
                except StopAsyncIteration:
                    await self._close_turn(incoming)
                    return
                next_message = None

                if response.data:
                    if self._last_user_speech_at is not None or self._speech_ended_at is not None:
                        # The gap the user actually experiences: they stop talking, then wait. It is counted from
                        # Live's last transcript of them and, separately, from the last speech-like sound the pump
                        # heard: when Live is slow to hear a turn its transcript comes late too, so only the second
                        # one says how long the user really waited.
                        heard_at = time.perf_counter()
                        gaps: list[str] = []
                        if self._last_user_speech_at is not None:
                            gaps.append(f"seconds_after_last_user_speech={heard_at - self._last_user_speech_at:.1f}")
                        if self._speech_ended_at is not None:
                            gaps.append(f"seconds_after_speech_end={heard_at - self._speech_ended_at:.1f}")
                        self._log_timing("VOICE_REPLY_LATENCY", " ".join(gaps))
                        self._last_user_speech_at = None
                        self._speech_ended_at = None
                    if self._tool_response_sent_at is not None:
                        # After a tool the wait is the model's again: how long it took to start speaking about it.
                        self._log_timing(
                            "VOICE_POST_TOOL_LATENCY",
                            f"seconds_after_tool_response={time.perf_counter() - self._tool_response_sent_at:.2f}",
                        )
                        self._tool_response_sent_at = None
                    yield VoiceEvent(type="audio", data=response.data)

                if response.tool_call:
                    for fc in response.tool_call.function_calls:
                        mj_name = gemini_name_to_mj(fc.name)
                        request_id = self._next_request_id()
                        heard_ago = (
                            f" seconds_after_last_user_speech={time.perf_counter() - self._last_user_speech_at:.2f}"
                            if self._last_user_speech_at is not None
                            else ""
                        )
                        self._log_timing("VOICE_TOOL_CALL", f"tool={mj_name} args={fc.args!r}{heard_ago}")
                        yield VoiceEvent(
                            type="tool_status",
                            detail={"phase": "started", "tool": mj_name, "args": fc.args or {}},
                        )
                        tool_started_at = time.perf_counter()
                        # Started as a task, not awaited here: this loop has to keep reading
                        # `session.receive()`, or the `interrupted` that arrives while this runs
                        # is never seen and the tool is never cancelled.
                        task = asyncio.create_task(
                            execute_voice_tool_call(fc.name, fc.args or {}, self.session_id, request_id)
                        )
                        in_flight[fc.id] = task
                        calls[fc.id] = (fc, mj_name, tool_started_at)

                if response.tool_call_cancellation:
                    logger.info("Live cancelled in-flight tool call(s): %s", response.tool_call_cancellation.ids)

                usage = getattr(response, "usage_metadata", None)
                total_tokens = getattr(usage, "total_token_count", None) if usage else None
                if total_tokens:
                    self._last_total_tokens = total_tokens

                self._log_live_vad(response)

                sc = response.server_content
                if sc:
                    if sc.interrupted:
                        # Barge-in: the user took the turn back. Stop the work, not just the
                        # audio - a tool that kept going after "stop" is the defect this is here
                        # for. Cancellation propagates into the in-flight run_task, so a
                        # destructive tool stops where it stands.
                        for call_id, task in list(in_flight.items()):
                            if not task.done():
                                task.cancel()
                        if in_flight:
                            self._log_timing(
                                "VOICE_INTERRUPT_CANCELLED_TOOLS", f"tools={sorted(calls[i][1] for i in in_flight)}"
                            )
                        yield VoiceEvent(type="interrupted")
                    if sc.output_transcription and sc.output_transcription.text:
                        self._log_timing("VOICE_ASSISTANT_SPEECH", f"text={sc.output_transcription.text!r}")
                        yield VoiceEvent(type="transcript_assistant", text=sc.output_transcription.text)
                    if sc.input_transcription and sc.input_transcription.text:
                        # Last time Live reported hearing the user - the closest signal we
                        # have to "they stopped talking here".
                        self._last_user_speech_at = time.perf_counter()
                        if self._speech_ended_at is not None and not self._speech_lag_logged:
                            # The first word of a turn Live has heard, counted from the end of the user's sound: a
                            # session that hears its user a minute late shows up here even when the reply itself is
                            # prompt once Live gets going.
                            self._speech_lag_logged = True
                            self._log_timing(
                                "VOICE_USER_SPEECH_LAG",
                                f"seconds_after_speech_end={self._last_user_speech_at - self._speech_ended_at:.1f}",
                            )
                        self._pending_user_transcript.append(sc.input_transcription.text)
                        self._log_timing("VOICE_USER_SPEECH", f"text={sc.input_transcription.text!r}")
                        yield VoiceEvent(type="transcript_user", text=sc.input_transcription.text)
                    if sc.turn_complete:
                        if self._last_total_tokens is not None:
                            self._log_timing("VOICE_TURN_TOKENS", f"total={self._last_total_tokens}")
                        if self._pending_user_transcript:
                            full_text = "".join(self._pending_user_transcript)
                            self._pending_user_transcript = []
                            previous_turn = self._previous_user_turn
                            self._previous_user_turn = full_text
                            # Storing a new fact only helps future turns/sessions, since
                            # this session's system_instruction is already fixed - so
                            # this must never delay delivering turn_complete to the user.
                            self._run_in_background(self._capture_memory(full_text, previous_text=previous_turn))
                        yield VoiceEvent(type="turn_complete")
                    # No turn-end check here: the real `session.receive()` generator ends itself
                    # when a turn completes, which is the same turn-over the `async for` this loop
                    # replaced did, and it arrives as StopAsyncIteration above. Returning on
                    # `sc.turn_complete` as well would cut a turn short on the last message of it.

    @staticmethod
    async def _close_turn(incoming: Any) -> None:
        """Let the turn's generator finish rather than leaving it suspended mid-iteration."""
        aclose = getattr(incoming, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()
