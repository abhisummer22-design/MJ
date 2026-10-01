"""The three guards the voice tool path was missing, each tested at the level the defect was.

A tool call decided by Gemini Live used to be awaited inline in the receive loop, so for the whole
of a tool's run nothing was reading `session.receive()`: an interrupt during a tool was never seen,
the tool finished, and its result was handed back to Live anyway. It was also unbounded, where both
text entry points wrap the identical call in `asyncio.wait_for`. And Live was offered all 51
registered tools where text chat is offered 21 curated ones.

The barge-in tests below are the point of the file: they assert the tool did not run to completion
and that nothing was sent to Live, not merely that the audio stopped.
"""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from mj.agent.llm_tools import LLM_TOOL_NAMES
from mj.agent.models import AgentResult, AgentStatus
from mj.core.config import Settings
from mj.tools.registry import get_default_tool_registry
from mj.voice import live_session, tool_bridge
from mj.voice import tool_executor as tool_executor_module
from mj.voice.live_session import LiveVoiceSession
from mj.voice.tool_executor import execute_voice_tool_call


def _source(module: Any) -> str:
    """A module's own text, for asserting where a value came from."""
    import inspect

    return inspect.getsource(module)


# --------------------------------------------------------------------------------------- fixtures


def _settings(**extra: object) -> Settings:
    return Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:", **extra)


@pytest.fixture
def voice_session() -> LiveVoiceSession:
    return LiveVoiceSession(session_id="voice-safety", settings=_settings())


@pytest.fixture(autouse=True)
def _quiet_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    """The session log is a file on disk; nothing here should write to it."""
    monkeypatch.setattr(live_session, "log_session_activity", lambda **_: None)


def _response(**fields: object) -> SimpleNamespace:
    base: dict[str, object] = {"data": None, "tool_call": None, "tool_call_cancellation": None, "server_content": None}
    return SimpleNamespace(**{**base, **fields})


def _tool_call(name: str = "system__delete_file", args: dict[str, Any] | None = None) -> SimpleNamespace:
    return SimpleNamespace(function_calls=[SimpleNamespace(id="fc-1", name=name, args=args or {"source": "r.txt"})])


def _interrupted() -> SimpleNamespace:
    return _response(
        server_content=SimpleNamespace(
            interrupted=True, output_transcription=None, input_transcription=None, turn_complete=False
        )
    )


class _ScriptedLiveSession:
    """A Live session that hands out a fixed script of messages, timed.

    The gap between messages is real waiting, so a tool started by one message is genuinely
    in flight when a later message is delivered - which is the window the defect lived in.
    """

    def __init__(self, script: list[tuple[float, SimpleNamespace]]) -> None:
        self._script = script
        self.tool_responses: list[Any] = []

    async def receive(self):
        for delay, response in self._script:
            if delay:
                await asyncio.sleep(delay)
            yield response

    async def send_tool_response(self, function_responses: list[Any]) -> None:
        self.tool_responses.extend(function_responses)

    async def send_realtime_input(self, audio: object = None, audio_stream_end: object = None) -> None:
        return None


class _SlowTool:
    """A tool that takes a long time, and records whether it ever finished its work."""

    def __init__(self, seconds: float, work: list[str]) -> None:
        self._seconds = seconds
        self._work = work
        self.started = 0
        self.cancelled = 0

    async def __call__(self, *args: object, **kwargs: object) -> AgentResult:
        self.started += 1
        try:
            await asyncio.sleep(self._seconds)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        # Reached only if the work ran to completion despite the interrupt.
        self._work.append("tool_finished")
        return AgentResult(status=AgentStatus.COMPLETED, summary="Deleted r.txt")


async def _drain_events(session: LiveVoiceSession, live: _ScriptedLiveSession, limit: float = 3.0) -> list[Any]:
    """Collect _drain's events until it goes quiet for `limit` seconds."""

    events: list[Any] = []
    drain = session._drain(live)
    try:
        while True:
            try:
                events.append(await asyncio.wait_for(drain.__anext__(), timeout=limit))
            except (StopAsyncIteration, TimeoutError):
                return events
    finally:
        await drain.aclose()


# ======================================================================================= DEFECT 1
# Barge-in: an interrupt must stop the work, not only the audio.


@pytest.mark.asyncio
async def test_an_interrupt_mid_tool_cancels_the_tool_and_its_result_is_never_delivered(voice_session, monkeypatch):
    """The defect: the tool ran to completion and its answer still went to Live.

    A slow tool is started, an interrupt arrives while it is in flight, and this asserts the work
    did not run and no function response was sent - not that playback stopped.
    """
    work: list[str] = []
    slow = _SlowTool(0.5, work)
    monkeypatch.setattr(live_session, "execute_voice_tool_call", slow)
    # The tool call, then the interrupt 50ms later - well inside the tool's 500ms run.
    live = _ScriptedLiveSession([(0.0, _response(tool_call=_tool_call())), (0.05, _interrupted()), (5.0, _response())])

    events = await _drain_events(voice_session, live, limit=1.2)

    assert slow.started == 1, "the tool should have been started"
    assert slow.cancelled == 1, "the interrupt must cancel the running tool, not let it finish"
    assert work == [], "the tool must not have run to completion after the user interrupted"
    assert live.tool_responses == [], "a cancelled tool's result must not be handed to Live"
    assert [event.type for event in events][:2] == ["tool_status", "interrupted"]
    assert events[0].detail["phase"] == "started"


@pytest.mark.asyncio
async def test_the_result_of_an_interrupted_tool_is_not_delivered_even_after_the_interrupt(
    voice_session, monkeypatch
):
    """The same thing observed from the other end: Live is never answered, at any point.

    The tool is given long enough that it *would* have finished if the cancel had not landed, and
    the session is then given time to deliver anything it might be holding.
    """
    work: list[str] = []
    slow = _SlowTool(0.3, work)
    monkeypatch.setattr(live_session, "execute_voice_tool_call", slow)
    live = _ScriptedLiveSession([(0.0, _response(tool_call=_tool_call())), (0.05, _interrupted()), (1.0, _response())])

    await _drain_events(voice_session, live, limit=1.5)

    assert work == []
    assert live.tool_responses == []


@pytest.mark.asyncio
async def test_an_interrupt_stops_every_tool_that_is_in_flight_not_just_the_first(voice_session, monkeypatch):
    """Two tool calls in one message, one interrupt: neither is left running."""
    work: list[str] = []
    calls = [
        SimpleNamespace(id="fc-1", name="system__delete_file", args={"source": "a.txt"}),
        SimpleNamespace(id="fc-2", name="system__delete_file", args={"source": "b.txt"}),
    ]
    slow = _SlowTool(0.5, work)
    monkeypatch.setattr(live_session, "execute_voice_tool_call", slow)
    live = _ScriptedLiveSession(
        [
            (0.0, _response(tool_call=SimpleNamespace(function_calls=calls))),
            (0.05, _interrupted()),
            (5.0, _response()),
        ]
    )

    events = await _drain_events(voice_session, live, limit=1.2)

    assert slow.started == 2
    assert slow.cancelled == 2, "both in-flight calls must be cancelled"
    assert work == []
    assert live.tool_responses == []
    # Both are reported as started, and both are closed out rather than left showing "Running".
    assert [e.detail["phase"] for e in events if e.type == "tool_status"] == [
        "started",
        "started",
        "finished",
        "finished",
    ]


@pytest.mark.asyncio
async def test_a_tool_that_finishes_before_the_interrupt_is_still_reported(voice_session, monkeypatch):
    """The fix must not eat results: a tool that finished first is answered as it always was.

    Cancellation only applies to work still running when the interrupt arrives, so a completed
    call is still handed to Live.
    """

    async def quick(*_: object, **__: object) -> AgentResult:
        return AgentResult(status=AgentStatus.COMPLETED, summary="Deleted r.txt")

    monkeypatch.setattr(live_session, "execute_voice_tool_call", quick)
    live = _ScriptedLiveSession([(0.0, _response(tool_call=_tool_call())), (0.2, _interrupted())])

    events = await _drain_events(voice_session, live, limit=1.0)

    assert [event.detail["phase"] for event in events if event.type == "tool_status"] == ["started", "finished"]
    assert len(live.tool_responses) == 1, "a completed tool is still answered"
    assert live.tool_responses[0].response["status"] == "success"


@pytest.mark.asyncio
async def test_a_tool_still_running_when_the_connection_ends_is_cancelled(voice_session, monkeypatch):
    """The same rule for the other way the session can stop: a client that disconnects.

    A tool left running after the socket is gone is the same defect with nobody left to interrupt.
    """
    work: list[str] = []
    slow = _SlowTool(30.0, work)
    monkeypatch.setattr(live_session, "execute_voice_tool_call", slow)
    live = _ScriptedLiveSession([(0.0, _response(tool_call=_tool_call()))])  # then the stream ends

    events = await _drain_events(voice_session, live, limit=1.0)

    assert slow.started == 1
    assert slow.cancelled == 1, "a tool outliving the session must be cancelled"
    assert work == []
    assert live.tool_responses == []
    # No closing status event, and none needed: the client that would have shown it is the one
    # that disconnected. The tool is only ever reported as "started" here.
    assert [event.detail["phase"] for event in events if event.type == "tool_status"] == ["started"]


@pytest.mark.asyncio
async def test_a_tool_that_raises_is_reported_as_a_failure_and_the_session_survives(voice_session, monkeypatch):
    """An exception in a tool must not take the voice session down with it."""

    async def broken(*_: object, **__: object) -> AgentResult:
        raise RuntimeError("the browser is not there")

    monkeypatch.setattr(live_session, "execute_voice_tool_call", broken)
    live = _ScriptedLiveSession([(0.0, _response(tool_call=_tool_call())), (0.1, _response(data=b"\x01"))])

    events = await _drain_events(voice_session, live, limit=1.0)

    assert any(event.type == "audio" and event.data == b"\x01" for event in events), "the session keeps reading"
    assert len(live.tool_responses) == 1
    assert live.tool_responses[0].response["status"] == "failed"


# ======================================================================================= DEFECT 2
# A voice tool call has to be bounded the way a text one is.


@pytest.mark.asyncio
async def test_a_voice_tool_call_is_given_the_agents_run_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """A hanging tool comes back as a timeout, not as a session that waits forever.

    `AGENT_RUN_TIMEOUT_SECONDS` is read from the controller's own policy config, which is the same
    bound and the same wording text chat uses - not a second timeout invented for voice.
    """
    controller = SimpleNamespace(
        config=SimpleNamespace(AGENT_RUN_TIMEOUT_SECONDS=0.2),
        loop=SimpleNamespace(run_task=_never_finishes),
    )
    monkeypatch.setattr(tool_executor_module, "get_default_agent_controller", lambda: controller)

    started = asyncio.get_running_loop().time()
    result = await execute_voice_tool_call("system__delete_file", {"source": "r.txt"}, "s", "req-1")
    elapsed = asyncio.get_running_loop().time() - started

    assert result.status is AgentStatus.FAILED
    assert result.error == "AGENT_TIMEOUT"
    assert result.summary == "Timed out after 0 seconds.", "worded as a text turn's timeout is"
    assert elapsed < 2.0, "the call must return on the bound, not when the tool decides to"


async def _never_finishes(*_: object, **__: object) -> AgentResult:
    await asyncio.sleep(30.0)
    raise AssertionError("unreachable")


def test_the_timeout_comes_from_the_agent_policy_config_not_a_constant_of_its_own():
    """Read from the controller's config, the same source `LLMTurnRunner` and `ConfirmationFlow` read."""
    from mj.agent.policy import AgentPolicyConfig

    source = _source(tool_executor_module)
    assert "AGENT_RUN_TIMEOUT_SECONDS" in source
    assert "asyncio.wait_for" in source
    # No module-level timeout of its own, which is how a second mechanism would have crept in.
    assert not [line for line in source.splitlines() if line.startswith(("TIMEOUT", "VOICE_TIMEOUT", "RUN_TIMEOUT"))]
    assert AgentPolicyConfig().AGENT_RUN_TIMEOUT_SECONDS == 60.0


# ======================================================================================= DEFECT 3
# Voice is offered the same curated tools text chat is offered, from the same source of truth.


def test_voice_is_offered_exactly_the_tools_text_chat_is_offered():
    """One list, imported - not a second one that can drift.

    `LLM_TOOL_NAMES` is the single source of truth, so a tool added for text chat is offered to
    voice with no edit here, and a tool removed stops being offered.
    """
    registry = get_default_tool_registry()
    offered = {d.name for d in tool_bridge.build_function_declarations(registry)}

    expected = {tool_bridge.mj_name_to_gemini(name) for name in LLM_TOOL_NAMES if registry.get(name) is not None}
    assert offered == expected
    assert offered == {tool_bridge.mj_name_to_gemini(name) for name in LLM_TOOL_NAMES}
    assert len(offered) == 21


def test_voice_is_no_longer_offered_the_whole_registry():
    """The 30 tools that were reachable only through the un-guarded channel are gone."""
    registry = get_default_tool_registry()
    registered = {tool.name for tool in registry.list_tools()}
    curated = set(LLM_TOOL_NAMES)

    assert len(registered) == 51
    assert len(registered - curated) == 30
    offered = {tool_bridge.gemini_name_to_mj(d.name) for d in tool_bridge.build_function_declarations(registry)}
    assert offered == curated, "voice must not reach a single tool text chat cannot"


@pytest.mark.parametrize(
    "tool_name",
    ["system.close_window", "system.move_file", "system.kill_process", "browser.type", "system.clear_chat"],
)
def test_the_tools_the_audit_flagged_are_no_longer_offered_to_voice(tool_name: str):
    """Named explicitly: the unconfirmed MEDIUM-risk ones and the rest of the gap."""
    registry = get_default_tool_registry()
    offered = {d.name for d in tool_bridge.build_function_declarations(registry)}
    assert tool_bridge.mj_name_to_gemini(tool_name) not in offered


def test_the_gates_that_remain_are_untouched():
    """Narrowing the catalogue must not have taken the HIGH-risk confirmation with it.

    `system.delete_file` and `system.power_control` are still offered, and both still ask.
    """
    from mj.security.models import RiskLevel
    from mj.security.risk import DEFAULT_TOOL_POLICIES

    registry = get_default_tool_registry()
    offered = {d.name for d in tool_bridge.build_function_declarations(registry)}

    assert tool_bridge.mj_name_to_gemini("system.delete_file") in offered
    assert DEFAULT_TOOL_POLICIES["system.delete_file"].risk_level is RiskLevel.HIGH
    assert DEFAULT_TOOL_POLICIES["system.delete_file"].confirmation_required is True
    assert tool_bridge.mj_name_to_gemini("system.power_control") in offered
    assert DEFAULT_TOOL_POLICIES["system.file_operations"].risk_level is RiskLevel.MEDIUM


def test_a_name_this_build_has_not_registered_is_skipped_rather_than_sent_to_live():
    """The same skip `build_llm_tool_specs` makes for a text turn, so one bad name is not fatal."""

    class Empty:
        def get(self, name: str) -> None:
            return None

    assert tool_bridge.build_function_declarations(Empty(), ("system.does_not_exist",)) == []  # type: ignore[arg-type]


def test_the_live_config_carries_the_narrowed_catalogue(voice_session: LiveVoiceSession):
    """The declarations actually handed to the Live connection, not just the helper's output."""
    declarations = voice_session._build_config().tools[0].function_declarations
    assert len(declarations) == 21
    assert "system__delete_file" in {d.name for d in declarations}
    assert "system__close_window" not in {d.name for d in declarations}


def test_the_tool_bridge_imports_the_catalogue_rather_than_restating_it():
    """Guards the fix against being undone by a future hand-written list."""
    from mj.agent import llm_tools

    assert tool_bridge.LLM_TOOL_NAMES is llm_tools.LLM_TOOL_NAMES
    source = _source(tool_bridge)
    assert "from mj.agent.llm_tools import LLM_TOOL_NAMES" in source
    # The default is the imported constant itself, not a copy of it.
    assert "names: Iterable[str] = LLM_TOOL_NAMES" in source
    # And it no longer walks the whole registry.
    assert "registry.list_tools()" not in source
