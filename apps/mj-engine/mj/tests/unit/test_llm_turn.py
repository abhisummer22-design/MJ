"""A chat turn in which the AI model chooses the PC tools: gating, running, reporting, and every way out.

The model is scripted (no network); the planner, the argument clean-up, the follow-up request and the
reporting are the real ones. The last section runs the real AgentLoop, permission engine and orchestrator
against mock tools, to show that a model's call is held to exactly the rules a keyword-routed one is.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import BaseModel

from mj.agent import AgentController, AgentPolicyConfig, AgentResult, AgentStatus, DuplicateRunError
from mj.agent.llm_turn import (
    MAX_HISTORY_MESSAGES,
    MAX_RECENT_ACTIONS,
    REPORT_HEADER,
    TOOL_USE_GUIDANCE,
    TURN_REMINDER,
    ChatContext,
    LLMTurnRunner,
    context_note,
    history_for_model,
)
from mj.agent.planner import MAX_PLAN_STEPS
from mj.ai.base import (
    AIHealthStatus,
    AIProvider,
    AIRequest,
    AIResponse,
    AIStreamEvent,
    AIToolCall,
    ChatMessagePayload,
    TextDelta,
    ToolCallsReady,
)
from mj.core.config import Settings
from mj.core.errors import AIEndpointUnreachableException, AIRequestException, AIToolsUnsupportedException
from mj.domain.enums import RiskLevel, TaskStepStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import ExecutionContext, register_execution_listener, unregister_execution_listener
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry

# ==========================================
# Test doubles
# ==========================================


class FakeProvider(AIProvider):
    """A scripted model. Each call to `stream_events` plays the next script.

    A script is a list of events; an exception in it is raised at that point (first, if it leads the list).
    A callable in it is awaited (to make the model slow). `closed` counts generators that were finished or closed.
    """

    def __init__(self, *scripts: list[Any]) -> None:
        self.default_model = "fake-model"
        self._scripts = list(scripts)
        self.requests: list[AIRequest] = []
        self.closed = 0
        self.last_stream_finish_reason: str | None = "stop"

    async def stream_events(self, request, **kwargs) -> AsyncIterator[AIStreamEvent]:
        self.requests.append(request)
        script = self._scripts.pop(0) if self._scripts else []
        try:
            for item in script:
                if isinstance(item, BaseException):
                    raise item
                if callable(item):
                    await item()
                else:
                    yield item
        finally:
            self.closed += 1

    async def generate(self, request, **kwargs) -> AIResponse:  # pragma: no cover - unused
        return AIResponse(content="", model="m")

    async def stream(self, request, **kwargs) -> AsyncIterator[str]:  # pragma: no cover - unused
        yield ""

    async def health_check(self) -> AIHealthStatus:  # pragma: no cover - unused
        return AIHealthStatus(status="ONLINE", reachable=True)

    async def get_model_info(self) -> dict:  # pragma: no cover - unused
        return {}


def text(*parts: str) -> list[Any]:
    return [TextDelta(p) for p in parts]


def call(name: str, **arguments: Any) -> ToolCallsReady:
    return ToolCallsReady([AIToolCall(id=f"c-{name}", name=name, arguments=arguments)])


def settings(**overrides: Any) -> Settings:
    base = {
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "AI_BASE_URL": "http://ai.test/v1",
        "AI_MODEL": "fake-model",
        "AGENT_LLM_ROUTING": "on",
        "AGENT_LLM_ROUTER_TIMEOUT": 1.0,
    }
    return Settings(_env_file=None, **{**base, **overrides})


class Args(BaseModel):
    """Loose arguments for mock tools, so a test can pass whatever the model would."""

    model_config = {"extra": "allow"}


class VolumeArgs(BaseModel):
    action: str = "get"
    value: float | None = None


class FileOpsArgs(BaseModel):
    operation: str
    source: str
    destination: str | None = None


class SourceArgs(BaseModel):
    source: str


class OpenArgs(BaseModel):
    query: str | None = None
    application: str | None = None


class MockTool(BaseTool):
    def __init__(self, name: str, schema: type[BaseModel], result: Any = None, risk: RiskLevel = RiskLevel.LOW) -> None:
        self.name = name
        self.description = f"mock {name}"
        self.args_schema = schema
        self.risk_level = risk
        self.side_effect = SideEffectType.NO_SIDE_EFFECT
        self.result = result
        self.executed: list[dict[str, Any]] = []

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.executed.append(arguments)
        return self.result if self.result is not None else {"ok": True}


def registry_with(*tools: BaseTool) -> ToolRegistry:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    return registry


def default_tools() -> dict[str, MockTool]:
    return {
        "volume": MockTool("system.volume_control", VolumeArgs, {"volume_percent": 30, "muted": False}),
        "open": MockTool("system.open_application", OpenArgs, {"application": "Notepad", "pid": os.getpid()}),
        "delete": MockTool("system.delete_file", SourceArgs, {"deleted": True}, RiskLevel.HIGH),
        "files": MockTool("system.file_operations", FileOpsArgs, {"done": True}, RiskLevel.MEDIUM),
    }


class Harness:
    """A runner wired to a scripted model and a fake AgentLoop, plus everything it did."""

    def __init__(self, provider: FakeProvider, *, tools: dict[str, MockTool] | None = None, cfg: Settings | None = None,
                 result: AgentResult | None = None, run_timeout: float = 5.0, slow_run: bool = False) -> None:
        self.provider = provider
        self.tools = tools if tools is not None else default_tools()
        self.settings = cfg or settings()
        self.tasks: list[Task] = []
        self.sessions: set[str] = set()
        self.events: list[dict[str, Any]] = []
        self._result = result
        self._slow = slow_run
        registry = registry_with(*self.tools.values())
        builder = AgentController(tool_registry=registry)._build_task
        self.runner = LLMTurnRunner(
            tool_registry=registry,
            provider_factory=lambda _settings: provider,
            settings_factory=lambda: self.settings,
            build_task=builder,
            run_task=self._fake_run_task,
            active_sessions=self.sessions,
            run_timeout=run_timeout,
        )

    async def _fake_run_task(self, task: Task, state: Any, context: ExecutionContext) -> AgentResult:
        self.tasks.append(task)
        if self._slow:
            await asyncio.sleep(10)
        if self._result is not None:
            return self._result
        for step in task.steps:
            step.status = TaskStepStatus.COMPLETED
            assert step.tool_call is not None
            step.tool_result = ToolResult(
                call_id=step.tool_call.call_id,
                tool_name=step.tool_call.tool_name,
                success=True,
                data={"message": f"{step.tool_call.tool_name} ran", "arguments": step.tool_call.arguments},
            )
        return AgentResult(status=AgentStatus.COMPLETED, task_id=task.task_id, summary="ok", verified=True)

    async def open(self, user_input: str = "do it", *, chat: ChatContext | None = None, session: str = "s1"):
        async def listener(event: dict[str, Any]) -> None:
            self.events.append(event)

        register_execution_listener(listener)
        self._listener = listener
        return await self.runner.open(
            user_input, session_id=session, request_id="req-1", conversation_id="conv-1", chat=chat, settings=self.settings
        )

    async def run(self, user_input: str = "do it", **kwargs: Any) -> tuple[str, Any]:
        turn = await self.open(user_input, **kwargs)
        assert turn is not None, "the turn was not opened"
        try:
            reply = "".join([piece async for piece in turn.pieces()])
        finally:
            unregister_execution_listener(self._listener)
        return reply, turn

    def event_types(self) -> list[str]:
        return [event["type"] for event in self.events]


# ==========================================
# When a turn is opened at all
# ==========================================


@pytest.mark.parametrize(
    ("mode", "env", "configured", "expected"),
    [
        ("auto", "development", "http://ai.test/v1", True),
        ("auto", "test", "http://ai.test/v1", False),  # tests never reach a network by themselves
        ("auto", "development", None, False),  # nothing to ask
        ("on", "test", None, True),
        ("ON", "development", None, True),
        ("off", "development", "http://ai.test/v1", False),
        ("", "development", "http://ai.test/v1", True),
    ],
)
def test_the_model_path_is_used_only_when_it_can_be(mode: str, env: str, configured: str | None, expected: bool):
    cfg = settings(AGENT_LLM_ROUTING=mode, APP_ENV=env, AI_BASE_URL=configured)

    assert Harness(FakeProvider(), cfg=cfg).runner.is_enabled(cfg) is expected


@pytest.mark.asyncio
async def test_a_disabled_runner_opens_nothing_and_never_calls_the_model():
    harness = Harness(FakeProvider(text("hi")), cfg=settings(AGENT_LLM_ROUTING="off"))

    assert await harness.open() is None
    assert harness.provider.requests == []


@pytest.mark.asyncio
async def test_a_runner_with_no_registered_tools_opens_nothing():
    assert await Harness(FakeProvider(text("hi")), tools={}).open() is None


@pytest.mark.asyncio
async def test_a_provider_that_cannot_be_built_means_keyword_routing():
    harness = Harness(FakeProvider(text("hi")))

    def broken(_settings: Settings) -> AIProvider:
        raise RuntimeError("no such provider")

    harness.runner._provider_factory = broken
    assert await harness.open() is None


@pytest.mark.asyncio
async def test_a_provider_without_function_calling_support_means_keyword_routing():
    harness = Harness(FakeProvider())
    harness.runner._provider_factory = lambda _settings: object()  # a duck-typed stand-in from before events existed

    assert await harness.open() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script",
    [
        [AIToolsUnsupportedException()],
        [AIEndpointUnreachableException()],
        [ValueError("boom")],
        [],  # the model said nothing at all
    ],
    ids=["no-function-calling", "unreachable", "unexpected-error", "empty-stream"],
)
async def test_a_model_that_cannot_answer_means_keyword_routing_and_is_cleaned_up(script: list[Any]):
    provider = FakeProvider(script)
    harness = Harness(provider)

    assert await harness.open() is None
    assert provider.closed == 1
    assert harness.sessions == set()  # nothing was left marked as running


@pytest.mark.asyncio
async def test_a_model_slower_than_the_limit_means_keyword_routing():
    async def slow() -> None:
        await asyncio.sleep(5)

    provider = FakeProvider([slow, *text("too late")])
    harness = Harness(provider, cfg=settings(AGENT_LLM_ROUTER_TIMEOUT=1.0))

    started = asyncio.get_running_loop().time()
    assert await harness.open() is None
    assert asyncio.get_running_loop().time() - started < 3
    assert provider.closed == 1


@pytest.mark.asyncio
async def test_a_session_already_running_is_refused():
    harness = Harness(FakeProvider(text("hi")))
    harness.sessions.add("s1")

    with pytest.raises(DuplicateRunError):
        await harness.open(session="s1")


# ==========================================
# The model just answers
# ==========================================


@pytest.mark.asyncio
async def test_a_plain_answer_streams_as_it_arrives_and_runs_nothing():
    harness = Harness(FakeProvider(text("Hello", " there")))

    reply, turn = await harness.run("hello")

    assert reply == "Hello there"
    assert turn.used_tools is False and turn.result is None
    assert harness.tasks == []
    assert harness.event_types() == ["AGENT_STARTED", "AGENT_COMPLETED"]
    assert harness.provider.requests[0].tool_choice == "auto"
    assert len(harness.provider.requests) == 1  # one call, so chat costs what it always did


@pytest.mark.asyncio
async def test_the_answer_reports_why_it_ended():
    provider = FakeProvider(text("cut off"))
    provider.last_stream_finish_reason = "length"

    _, turn = await Harness(provider).run()

    assert turn.finish_reason == "length"


@pytest.mark.asyncio
async def test_the_model_is_offered_the_catalogue_the_guidance_and_the_conversation():
    history = [
        ChatMessagePayload(role="user", content="earlier question"),
        ChatMessagePayload(role="assistant", content="earlier answer"),
        ChatMessagePayload(role="user", content="volume badhao"),
    ]
    harness = Harness(FakeProvider(text("ok")))

    await harness.run("volume badhao", chat=ChatContext(history=history))

    request = harness.provider.requests[0]
    assert [message.role for message in request.messages] == ["system", "user", "assistant", "user"]
    assert request.messages[0].content.endswith(TOOL_USE_GUIDANCE)
    assert request.messages[-1].content == "volume badhao" + TURN_REMINDER  # nothing else has happened yet
    assert {spec["function"]["name"] for spec in request.tools or []} == {
        "system__volume_control",
        "system__open_application",
        "system__delete_file",
        "system__file_operations",
    }
    assert request.stream is True and request.model == "fake-model"


@pytest.mark.asyncio
async def test_history_is_trimmed_and_the_current_message_is_always_last():
    long_history = [
        ChatMessagePayload(role="user" if i % 2 == 0 else "assistant", content=f"m{i}") for i in range(30)
    ]
    harness = Harness(FakeProvider(text("ok")))

    await harness.run("the new one", chat=ChatContext(history=long_history))  # history ends on an assistant turn

    messages = harness.provider.requests[0].messages
    assert len(messages) == 1 + MAX_HISTORY_MESSAGES + 1  # the persisted history did not include this message
    assert messages[-1].role == "user" and messages[-1].content == "the new one" + TURN_REMINDER


@pytest.mark.asyncio
async def test_with_no_history_the_message_itself_is_sent():
    harness = Harness(FakeProvider(text("ok")))

    await harness.run("kuch bhi")

    assert [m.content for m in harness.provider.requests[0].messages[1:]] == ["kuch bhi" + TURN_REMINDER]


@pytest.mark.asyncio
async def test_remembered_facts_and_preferences_still_reach_the_model():
    harness = Harness(FakeProvider(text("ok")))
    chat = ChatContext(memory_context=[{"content": "the user's dog is called Bruno"}])

    await harness.run("hi", chat=chat)

    assert "Bruno" in harness.provider.requests[0].messages[0].content


# ==========================================
# The model asks for a tool
# ==========================================


@pytest.mark.asyncio
async def test_a_call_runs_and_the_model_then_words_the_real_outcome():
    provider = FakeProvider([call("system__volume_control", action="set", value=30)], text("Volume 30% kar diya."))
    harness = Harness(provider)

    reply, turn = await harness.run("volume 30 kar do")

    assert reply == "Volume 30% kar diya."
    assert turn.used_tools is True and turn.result is not None and turn.result.status == AgentStatus.COMPLETED

    (task,) = harness.tasks
    (step,) = task.steps
    assert step.tool_call is not None
    assert (step.tool_call.tool_name, step.tool_call.arguments) == ("system.volume_control", {"action": "set", "value": 30})
    assert "volume control" in step.description

    followup = provider.requests[1]
    assert followup.tool_choice == "none"  # same catalogue as before, calls switched off, so a local model keeps its cache
    assert followup.tools == provider.requests[0].tools
    assert followup.messages[0] == provider.requests[0].messages[0]
    reported = followup.messages[-1].content
    assert reported.startswith("volume 30 kar do") or "do it" in reported
    assert REPORT_HEADER in reported and "system.volume_control" in reported and "SUCCESS" in reported
    assert TURN_REMINDER not in reported  # it would contradict 'reply now'
    assert harness.event_types()[0] == "AGENT_STARTED"


def _search_task(data: dict[str, Any]) -> Task:
    """A finished task whose one step was a web search that reported `data`."""
    call_ = ToolCall(
        call_id="c1", tool_name="web.search", arguments={"query": "latest gemini model"}, task_id="t1", step_id="s1"
    )
    result = ToolResult(call_id="c1", tool_name="web.search", success=True, data=data)
    step = TaskStep(
        step_id="s1", task_id="t1", sequence=0, description="web search", tool_call=call_, tool_result=result
    )
    return Task(task_id="t1", user_request="latest gemini model konsa hai", session_id="s1", conversation_id=None, steps=[step])


def test_a_web_search_reaches_the_model_as_results_it_can_answer_from():
    data = {
        "query": "latest gemini model",
        "results": [
            {
                "title": "Gemini models",
                "url": "https://ai.google.dev/gemini-api/docs/models",
                "snippet": "The newest Gemini models are Gemini 3.8 Flash and Gemini 3.8 Live.",
                "source_domain": "ai.google.dev",
                "rank": 1,
                "score": 1.3,
                "retrieved_at": "2026-09-26T10:00:00Z",
            }
        ],
        "total_found": 1,
        "provider": "duckduckgo",
        "execution_time_ms": 812.5,
        "status": "COMPLETED",
    }

    report = LLMTurnRunner.build_report(_search_task(data), None, [])

    assert "web.search" in report and "SUCCESS" in report
    assert "Gemini 3.8 Flash" in report and "ai.google.dev" in report
    assert "retrieved_at" not in report and "execution_time_ms" not in report  # nothing a model can answer from


def test_the_guidance_sends_what_can_be_newer_than_the_models_training_to_a_search():
    assert "web__search" in TOOL_USE_GUIDANCE
    assert "latest" in TOOL_USE_GUIDANCE and "Never answer these from memory" in TOOL_USE_GUIDANCE
    assert "settled general knowledge" in TOOL_USE_GUIDANCE  # so that it does not mean a search for everything
    assert "recent or changing" in TURN_REMINDER


@pytest.mark.asyncio
async def test_what_the_model_said_before_the_call_is_kept_and_kept_apart_from_the_report():
    provider = FakeProvider([*text("Sure, "), call("system__open_application", query="notepad")], text("Done."))

    reply, _ = await Harness(provider).run("open notepad")

    assert reply == "Sure, \n\nDone."


@pytest.mark.asyncio
async def test_calls_the_model_spells_with_dots_are_understood():
    provider = FakeProvider([call("system.open_application", query="notepad")], text("ok"))
    harness = Harness(provider)

    await harness.run("open notepad")

    assert harness.tasks[0].steps[0].tool_call.tool_name == "system.open_application"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_several_calls_run_as_one_task_in_order_without_repeats():
    provider = FakeProvider(
        [
            ToolCallsReady(
                [
                    AIToolCall(name="system__open_application", arguments={"query": "chrome"}),
                    AIToolCall(name="system__volume_control", arguments={"action": "mute"}),
                    AIToolCall(name="system__volume_control", arguments={"action": "mute"}),  # said twice
                ]
            )
        ],
        text("ok"),
    )
    harness = Harness(provider)

    await harness.run("chrome kholo aur mute karo")

    (task,) = harness.tasks
    assert [(s.tool_call.tool_name, s.tool_call.arguments) for s in task.steps if s.tool_call] == [
        ("system.open_application", {"query": "chrome"}),
        ("system.volume_control", {"action": "mute"}),
    ]


@pytest.mark.asyncio
async def test_more_calls_than_the_limit_are_not_run_and_the_user_is_told():
    many = [AIToolCall(name="system__volume_control", arguments={"action": "set", "value": n}) for n in range(MAX_PLAN_STEPS + 2)]
    provider = FakeProvider([ToolCallsReady(many)], text("ok"))
    harness = Harness(provider)

    await harness.run("volume 30 kar do")

    assert len(harness.tasks[0].steps) == MAX_PLAN_STEPS
    assert "at most" in provider.requests[1].messages[-1].content


@pytest.mark.asyncio
async def test_the_backend_only_arguments_never_reach_the_tool():
    provider = FakeProvider(
        [call("system__file_operations", operation="copy", source="a", destination="b", overwrite_authorized=True, force=True)],
        text("ok"),
    )
    harness = Harness(provider)

    await harness.run("copy a to b")

    assert harness.tasks[0].steps[0].tool_call.arguments == {"operation": "copy", "source": "a", "destination": "b"}  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_a_delete_asked_for_through_the_file_tool_goes_to_the_confirming_tool():
    provider = FakeProvider([call("system__file_operations", operation="delete", source="C:/x/old.txt")], text("ok"))
    harness = Harness(provider)

    await harness.run("delete old.txt")

    step = harness.tasks[0].steps[0]
    assert step.tool_call is not None
    assert (step.tool_call.tool_name, step.tool_call.arguments) == ("system.delete_file", {"source": "C:/x/old.txt"})


# ==========================================
# A call that must not run
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bad_call", "expected_note"),
    [
        (AIToolCall(name="system__get_volume", arguments={}), "is not something MJ can do"),  # an alias: real but not on offer
        (AIToolCall(name="system__format_disk", arguments={"drive": "C"}), "is not something MJ can do"),
        (AIToolCall(name="system__volume_control", arguments={}, error="arguments were not valid JSON (x)"), "not valid JSON"),
        (AIToolCall(name="system__file_operations", arguments={"operation": "copy"}), "invalid arguments"),  # no source
        (AIToolCall(name="system__volume_control", arguments={"value": "loud"}), "invalid arguments"),
    ],
    ids=["alias", "invented", "unreadable", "missing-argument", "wrong-type"],
)
async def test_a_call_that_cannot_run_is_not_run_and_the_model_says_why(bad_call: AIToolCall, expected_note: str):
    provider = FakeProvider([ToolCallsReady([bad_call])], text("Kya source file chahiye?"))
    harness = Harness(provider)

    reply, turn = await harness.run("do something")

    assert reply == "Kya source file chahiye?"
    assert harness.tasks == []
    assert turn.result is None
    assert expected_note in provider.requests[1].messages[-1].content
    assert all(tool.executed == [] for tool in harness.tools.values())
    assert "AGENT_COMPLETED" in harness.event_types()


@pytest.mark.asyncio
async def test_a_bad_call_alongside_a_good_one_runs_only_the_good_one():
    provider = FakeProvider(
        [ToolCallsReady([AIToolCall(name="nope", arguments={}), AIToolCall(name="system__volume_control", arguments={"action": "mute"})])],
        text("ok"),
    )
    harness = Harness(provider)

    await harness.run("volume mute karo")

    assert [s.tool_call.tool_name for s in harness.tasks[0].steps if s.tool_call] == ["system.volume_control"]
    report = provider.requests[1].messages[-1].content
    assert "SUCCESS" in report and "is not something MJ can do" in report


# ==========================================
# Reporting what happened
# ==========================================


@pytest.mark.asyncio
async def test_when_the_model_cannot_word_the_report_a_plain_one_is_given():
    provider = FakeProvider([call("system__volume_control", action="mute")], [AIEndpointUnreachableException()])

    reply, _ = await Harness(provider).run("mute karo")

    assert "system.volume_control ran" in reply  # the tool's own message, from the result


@pytest.mark.asyncio
async def test_a_model_that_says_nothing_about_the_report_is_covered_too():
    provider = FakeProvider([call("system__open_application", query="notepad")], [])

    reply, _ = await Harness(provider).run("open notepad")

    assert reply.startswith("system.open_application ran")


@pytest.mark.asyncio
async def test_a_call_the_model_makes_while_wording_the_report_is_ignored_not_run():
    provider = FakeProvider([call("system__volume_control", action="mute")], [call("system__volume_control", action="set", value=100)])
    harness = Harness(provider)

    reply, _ = await harness.run("mute karo")

    assert len(harness.tasks) == 1  # the follow-up's call was not run
    assert "ran" in reply  # and the plain account stands in for the words it never wrote


@pytest.mark.asyncio
async def test_a_reply_cut_short_keeps_what_was_said():
    provider = FakeProvider([call("system__volume_control", action="mute")], [*text("Volume mute ho gaya, "), AIEndpointUnreachableException()])

    reply, _ = await Harness(provider).run("mute karo")

    assert reply == "Volume mute ho gaya, "


@pytest.mark.asyncio
async def test_a_failed_action_is_reported_to_the_model_as_failed():
    failed = AgentResult(status=AgentStatus.FAILED, task_id="t", summary="Task stopped at step 'step_1': tool exploded", error="STEP_EXECUTION_FAILED")
    provider = FakeProvider([call("system__open_application", query="nothing")], text("Woh app nahi mila."))
    harness = Harness(provider, result=failed)

    reply, turn = await harness.run("open nothing")

    assert reply == "Woh app nahi mila."
    assert turn.result is failed
    assert "tool exploded" in provider.requests[1].messages[-1].content


@pytest.mark.asyncio
async def test_a_failed_action_is_still_reported_when_the_model_cannot_be_reached():
    failed = AgentResult(status=AgentStatus.FAILED, task_id="t", summary="tool exploded", error="STEP_EXECUTION_FAILED")
    provider = FakeProvider([call("system__open_application", query="nothing")], [AIEndpointUnreachableException()])

    reply, _ = await Harness(provider, result=failed).run("open nothing")

    assert "tool exploded" in reply


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (AgentStatus.WAITING_CONFIRMATION, "Action requires your confirmation: Please confirm."),
        (AgentStatus.ABORTED, "Action stopped: Please confirm."),
        (AgentStatus.WAITING_USER, "Please confirm."),
        (AgentStatus.CANCELLED, "Please confirm."),
    ],
)
async def test_a_run_waiting_on_the_user_or_stopped_is_worded_by_the_engine_not_the_model(status: AgentStatus, expected: str):
    stopped = AgentResult(status=status, task_id="t", summary="Please confirm.")
    provider = FakeProvider([call("system__delete_file", source="a.txt")])
    harness = Harness(provider, result=stopped)

    reply, turn = await harness.run("delete a.txt")

    assert reply == expected
    assert len(provider.requests) == 1  # no follow-up: the model has nothing to add
    assert turn.result is stopped


@pytest.mark.asyncio
async def test_a_run_that_takes_too_long_is_a_failure_that_is_reported():
    provider = FakeProvider([call("system__volume_control", action="mute")], text("Kaam time pe nahi hua."))
    harness = Harness(provider, run_timeout=0.2, slow_run=True)

    reply, turn = await harness.run("mute karo")

    assert reply == "Kaam time pe nahi hua."
    assert turn.result is not None and turn.result.status == AgentStatus.FAILED and turn.result.error == "AGENT_TIMEOUT"
    assert "Timed out" in provider.requests[1].messages[-1].content
    assert "AGENT_FAILED" in harness.event_types()


# ==========================================
# What the model is told about earlier actions
# ==========================================


class Row:
    """A stored message, as the database returns one."""

    def __init__(self, role: str, content: str, actions: list[str] | None = None) -> None:
        self.role = role
        self.content = content
        self.metadata_json = {"actions": actions} if actions else {}


def test_conversation_replies_are_kept_and_action_replies_are_taken_out():
    rows = [
        Row("user", "hello"),
        Row("assistant", "Hello! How can I help?"),
        Row("user", "calculator kholo"),
        Row("assistant", "Calculator khul gaya.", actions=["open application (query=Calculator)"]),
        Row("user", "aap kaun ho"),
        Row("assistant", "Main MJ hoon."),
        Row("user", "volume kitna hai"),
    ]

    messages, actions = history_for_model(rows)

    assert [(m.role, m.content) for m in messages] == [
        ("user", "hello"),
        ("assistant", "Hello! How can I help?"),
        ("user", "aap kaun ho"),
        ("assistant", "Main MJ hoon."),
        ("user", "volume kitna hai"),
    ]
    assert actions == ["open application (query=Calculator)"]


def test_the_action_command_goes_with_its_reply_but_the_current_message_stays():
    rows = [Row("user", "mute karo"), Row("assistant", "Mute ho gaya.", actions=["volume control (action=mute)"]), Row("user", "unmute karo")]

    messages, _ = history_for_model(rows)

    assert [m.content for m in messages] == ["unmute karo"]


def test_actions_are_listed_oldest_first_and_only_the_latest_are_kept():
    rows: list[Row] = []
    for n in range(MAX_RECENT_ACTIONS + 3):
        rows += [Row("user", f"cmd {n}"), Row("assistant", f"done {n}", actions=[f"action {n}"])]
    rows.append(Row("user", "now"))

    _, actions = history_for_model(rows)

    assert actions == [f"action {n}" for n in range(3, MAX_RECENT_ACTIONS + 3)]


@pytest.mark.parametrize(
    "legacy_reply",
    [
        "All 1 task step(s) completed and verified successfully.",
        "All 3 task step(s) completed and verified successfully.",
        "Action requires your confirmation: High-risk action 'system.delete_file' requires explicit user confirmation.",
        "Action stopped: Task stopped at step 'step_1': it failed",
    ],
)
def test_replies_the_keyword_router_wrote_before_metadata_existed_count_as_action_replies(legacy_reply: str):
    rows = [Row("user", "delete report.txt"), Row("assistant", legacy_reply), Row("user", "hello")]

    messages, actions = history_for_model(rows)

    assert [m.content for m in messages] == ["hello"]
    assert actions == ["an earlier command"]


def test_a_user_message_with_no_reply_yet_is_kept_and_rows_without_metadata_are_fine():
    class Bare:
        role = "user"
        content = "one"

    rows = [Bare(), Row("user", "two"), Row("assistant", "answer")]

    messages, actions = history_for_model(rows)

    assert [(m.role, m.content) for m in messages] == [("user", "one"), ("user", "two"), ("assistant", "answer")]
    assert actions == []


def test_system_rows_are_ignored():
    rows = [Row("system", "you are..."), Row("user", "hi")]

    messages, _ = history_for_model(rows)

    assert [m.role for m in messages] == ["user"]


def test_the_note_lists_what_was_done_and_is_empty_when_nothing_was():
    assert context_note([]) == ""

    note = context_note(["open application (query=Calculator)", "volume control (action=mute)"])

    assert "open application (query=Calculator); volume control (action=mute)" in note
    assert "not from the user" in note and "Do not repeat" in note


@pytest.mark.asyncio
async def test_the_model_is_told_what_was_done_before_and_only_when_deciding():
    provider = FakeProvider([call("system__window_control", action="close")], text("Band kar diya."))
    harness = Harness(provider)
    chat = ChatContext(recent_actions=["open application (query=Calculator)"])

    await harness.run("isko band karo", chat=chat)

    deciding = provider.requests[0].messages[-1].content
    assert deciding.startswith("isko band karo")
    assert "open application (query=Calculator)" in deciding and deciding.endswith(TURN_REMINDER)
    replying = provider.requests[1].messages[-1].content
    assert "open application (query=Calculator)" not in replying and TURN_REMINDER not in replying


@pytest.mark.asyncio
async def test_a_turn_records_what_it_did_for_the_conversation():
    provider = FakeProvider([call("system__volume_control", action="set", value=30)], text("ok"))
    harness = Harness(provider)

    _, turn = await harness.run("volume 30 kar do")

    assert turn.actions == ["volume control (action=set, value=30)"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "suffix"),
    [
        (AgentStatus.WAITING_CONFIRMATION, "(not done: waiting for the user to confirm)"),
        (AgentStatus.FAILED, "(failed)"),
        (AgentStatus.ABORTED, "(not done)"),
    ],
)
async def test_an_action_that_did_not_happen_is_not_recorded_as_done(status: AgentStatus, suffix: str):
    provider = FakeProvider([call("system__delete_file", source="a.txt")], text("ok"))
    harness = Harness(provider, result=AgentResult(status=status, task_id="t", summary="nope"))

    _, turn = await harness.run("delete a.txt")

    assert turn.actions == [f"delete file (source=a.txt) {suffix}"]


@pytest.mark.asyncio
async def test_a_turn_that_only_talked_records_no_actions():
    _, turn = await Harness(FakeProvider(text("hi"))).run("hello")

    assert turn.actions == []


# ==========================================
# Cleaning up
# ==========================================


@pytest.mark.asyncio
async def test_the_session_is_released_when_the_turn_finishes():
    harness = Harness(FakeProvider(text("hi")))

    await harness.run("hello", session="s9")

    assert harness.sessions == set()
    assert harness.provider.closed == 1


@pytest.mark.asyncio
async def test_stopping_early_releases_everything():
    provider = FakeProvider(text("one ", "two ", "three"))
    harness = Harness(provider)
    turn = await harness.open("count")
    assert turn is not None

    pieces = turn.pieces()
    assert await anext(pieces) == "one "
    await pieces.aclose()  # the user pressed stop

    unregister_execution_listener(harness._listener)
    assert harness.sessions == set()
    assert provider.closed == 1


@pytest.mark.asyncio
async def test_closing_twice_is_harmless():
    harness = Harness(FakeProvider(text("hi")))
    turn = await harness.open()
    assert turn is not None

    await turn.aclose()
    await turn.aclose()

    unregister_execution_listener(harness._listener)
    assert harness.sessions == set()


@pytest.mark.asyncio
async def test_an_error_while_streaming_is_reported_and_raised():
    provider = FakeProvider([*text("half"), AIEndpointUnreachableException()])
    harness = Harness(provider)
    turn = await harness.open()
    assert turn is not None

    with pytest.raises(AIEndpointUnreachableException):
        async for _ in turn.pieces():
            pass

    unregister_execution_listener(harness._listener)
    assert "AGENT_FAILED" in harness.event_types()
    assert harness.sessions == set()


# ==========================================
# Through the real AgentLoop
# ==========================================


class RealLoopHarness:
    """The runner wired into a real AgentController (real permission engine, orchestrator, verification)."""

    def __init__(self, provider: FakeProvider, tools: dict[str, MockTool]) -> None:
        self.tools = tools
        self.provider = provider
        registry = registry_with(*tools.values())
        self.controller = AgentController(
            tool_registry=registry,
            policy_config=AgentPolicyConfig(AGENT_MAX_ITERATIONS=5, AGENT_RUN_TIMEOUT_SECONDS=10.0, AGENT_MAX_RECOVERY_LOOPS=2),
        )
        self.controller._provider_for = lambda _settings: provider  # type: ignore[method-assign]

    async def chat(self, message: str) -> tuple[str, Any]:
        turn = await self.controller.open_llm_turn(message, session_id="real", conversation_id=None, settings=settings())
        assert turn is not None
        return "".join([piece async for piece in turn.pieces()]), turn


@pytest.mark.asyncio
async def test_a_model_call_goes_through_the_real_loop_and_runs_the_tool():
    tools = default_tools()
    provider = FakeProvider([call("system__open_application", query="notepad")], text("Notepad khul gaya."))

    reply, turn = await RealLoopHarness(provider, tools).chat("notepad kholo")

    assert reply == "Notepad khul gaya."
    assert tools["open"].executed and tools["open"].executed[0]["query"] == "notepad"
    assert turn.result is not None and turn.result.status == AgentStatus.COMPLETED and turn.result.verified


@pytest.mark.asyncio
async def test_a_model_asking_to_delete_is_stopped_at_the_confirmation_gate_and_nothing_is_deleted():
    tools = default_tools()
    provider = FakeProvider([call("system__delete_file", source="C:/Users/me/report.txt")])

    reply, turn = await RealLoopHarness(provider, tools).chat("delete report.txt")

    assert turn.result is not None and turn.result.status == AgentStatus.WAITING_CONFIRMATION
    assert reply.startswith("Action requires your confirmation")
    assert tools["delete"].executed == []


@pytest.mark.asyncio
async def test_a_delete_through_the_general_file_tool_is_stopped_at_the_gate_too():
    tools = default_tools()
    provider = FakeProvider([call("system__file_operations", operation="delete", source="C:/Users/me/report.txt")])

    _, turn = await RealLoopHarness(provider, tools).chat("delete report.txt")

    assert turn.result is not None and turn.result.status == AgentStatus.WAITING_CONFIRMATION
    assert tools["delete"].executed == [] and tools["files"].executed == []


@pytest.mark.asyncio
async def test_a_tool_the_model_invents_is_never_run_by_the_real_loop():
    tools = default_tools()
    provider = FakeProvider([call("system__format_disk", drive="C")], text("Woh main nahi kar sakta."))

    reply, turn = await RealLoopHarness(provider, tools).chat("format c")

    assert reply == "Woh main nahi kar sakta."
    assert turn.result is None
    assert all(tool.executed == [] for tool in tools.values())


# ==========================================
# An endpoint that refuses the follow-up request itself
# ==========================================


@pytest.mark.asyncio
async def test_a_refused_report_request_is_asked_again_without_tools():
    """An endpoint that dislikes tool_choice="none" must not cost the user the model's own wording."""
    provider = FakeProvider(
        [call("system__volume_control", action="mute")],
        [AIRequestException("tool_choice is not supported")],
        text("Volume mute ho gaya."),
    )

    reply, _ = await Harness(provider).run("mute karo")

    assert reply == "Volume mute ho gaya."
    assert len(provider.requests) == 3
    assert provider.requests[1].tool_choice == "none" and provider.requests[1].tools
    assert provider.requests[2].tools is None and provider.requests[2].tool_choice is None


@pytest.mark.asyncio
async def test_when_both_report_requests_are_refused_the_plain_summary_is_used():
    provider = FakeProvider(
        [call("system__volume_control", action="mute")],
        [AIRequestException("no")],
        [AIRequestException("still no")],
    )

    reply, _ = await Harness(provider).run("mute karo")

    assert "system.volume_control ran" in reply
    assert len(provider.requests) == 3


@pytest.mark.asyncio
async def test_a_model_that_is_simply_down_is_not_asked_twice_for_the_report():
    provider = FakeProvider([call("system__volume_control", action="mute")], [AIEndpointUnreachableException()])

    reply, _ = await Harness(provider).run("mute karo")

    assert "ran" in reply
    assert len(provider.requests) == 2


def test_the_reminder_tells_the_model_not_to_ask_whether_to_proceed():
    """Measured on the real model (HANDOVER 4.5): without these sentences it sometimes answered a risky command with
    "kya aap waaqai...?" instead of calling, and that reply in the history made it do so for the next one."""
    lowered = TURN_REMINDER.lower()

    assert "are you sure" in lowered  # naming the question is what made the difference
    assert "the app itself asks the user" in lowered  # and saying who does ask
    assert "mistake" in lowered  # and calling an earlier question wrong


# ==========================================
# One rule about asking, and one about a follow-up
# ==========================================


def test_there_is_one_rule_about_asking_and_the_two_halves_of_it_agree():
    """The guidance and the reminder were 22 lines apart and pulled opposite ways.

    `TOOL_USE_GUIDANCE` said to "ask one short question instead of calling" whenever a detail was "missing or
    unclear", while `TURN_REMINDER` banned asking in any language. A small model reads both and picks one:
    asked-instead-of-acting won, and it repeated one clarification ("please poora sentence likhein") four
    times in a session. There is now one rule in both places, and it gives the same answer either way: a
    question is for a detail the user must supply and cannot be guessed, and nothing else.
    """
    guidance, reminder = TOOL_USE_GUIDANCE.lower(), TURN_REMINDER.lower()

    assert "missing or unclear" not in guidance, "the old 'ask instead of calling' rule is still here"
    assert "ask one short question instead of calling" not in guidance
    # The guidance now names the one reason a question is for, and bounds it by what cannot be guessed.
    assert "a detail the user must supply" in guidance and "cannot guess" in guidance
    assert "act on the rest" in guidance  # acting is still the default, not asking
    # The two things that are never a question are excluded in both places, so neither pulls the other way.
    assert "never ask whether to go ahead" in guidance
    assert "never ask again" in guidance and "already asked" in guidance
    assert "or whether to proceed" in reminder  # the measured sentence, kept word for word
    assert "already asked for is not a reason to ask again" in reminder


def test_the_reminder_was_added_to_and_not_swapped_for_a_shorter_one():
    """Measured: a shorter reminder left 18 of 36 slipping after one slip, where the long one left 0 of 108.

    So the two new rules are appended to the measured wording, which is still there word for word, and the
    multi-turn structure the model was tuned on is untouched.
    """
    measured = (
        "Do not ask 'are you sure?' or whether to proceed, in any language: call the function, and the app "
        "itself asks the user if that is needed. If an earlier reply asked such a question, that was a "
        "mistake: do not repeat it."
    )

    assert measured in TURN_REMINDER
    assert TURN_REMINDER.startswith("\n\n[MJ note: if this asks for an action on the PC")
    assert TURN_REMINDER.endswith("]")


def test_the_model_is_told_a_short_follow_up_means_the_page_that_is_open():
    """A song asked to be played on an already-open YouTube was searched for again, and no rule said not to.

    The rule lives in `TURN_REMINDER`, which is the message a small model reads last, and points at
    browser__click and browser__scroll rather than at opening or searching again.
    """
    assert "browser__click" in TURN_REMINDER and "browser__scroll" in TURN_REMINDER
    assert "play kro" in TURN_REMINDER and "scroll kro" in TURN_REMINDER
    assert "page that is open" in TURN_REMINDER
    assert "not opening or searching again" in TURN_REMINDER


def test_the_guidance_says_what_the_two_new_browser_tools_are_for():
    """Where they apply, and that they do not replace the tool that opens or finds something."""
    assert "browser__click" in TOOL_USE_GUIDANCE and "browser__scroll" in TOOL_USE_GUIDANCE
    assert "already open" in TOOL_USE_GUIDANCE
    assert "Everything else still goes through the tool that opens or finds it" in TOOL_USE_GUIDANCE


def test_a_follow_up_is_not_described_so_broadly_that_it_stops_meaning_open():
    """Measured on the real model (HANDOVER 4.5 gate), and it cost 7 of 35 to find out.

    An earlier wording said "a short follow-up is not a fresh request" and told the model that "play kro"
    means act rather than open. Every "kholo" command then stopped meaning OPEN: "calculator kholo" became
    system__window_control action=find, "chrome kholo" became browser.open at chrome.com, and "downloads
    folder kholo" became a window find. 28 of 35, against 35 of 35 for the catalogue alone with the old
    prompt. "kholo" is an explicit open verb in the rules below, so the follow-up rule has to be worded
    around it rather than against it, which is why it names a page that is open and stops there.
    """
    guidance = TOOL_USE_GUIDANCE.lower()

    assert "is not a fresh request" not in guidance, "this wording broke every 'kholo' command"
    assert "not open or search for it again" not in guidance
    # What the wording has to leave alone: the verb glossary that says kholo means open.
    assert "kholo, chalu karo, chalao = open or start" in TOOL_USE_GUIDANCE


def test_the_model_is_told_not_to_ask_a_second_time_for_the_same_detail():
    """Nothing said it had already asked, so it did: one clarification sentence appeared four times.

    Both places name it - an earlier reply that asked is not a reason to ask again - and the reminder also
    says what to do instead, because "do not repeat it" alone leaves the model with nothing to put in its
    reply.
    """
    for text in (TOOL_USE_GUIDANCE.lower(), TURN_REMINDER.lower()):
        assert "already asked" in text, "an earlier question is not recognised as one"
    assert "name what is missing and stop" in TURN_REMINDER.lower()
