"""The /ws chat when the AI model chooses the PC tools: what the client sees, and what is saved.

The model is scripted at the adapter (no network) and the agent controller is swapped for one with mock
tools, so a "tool call" from the model cannot touch the machine running the tests.
"""

import os
from collections.abc import AsyncIterator, Callable
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from mj.agent import AgentController, AgentPolicyConfig
from mj.ai import get_ai_provider
from mj.ai.base import AIStreamEvent, AIToolCall, TextDelta, ToolCallsReady
from mj.core.config import Settings
from mj.core.errors import AIEndpointUnreachableException, AIToolsUnsupportedException
from mj.domain.enums import RiskLevel
from mj.execution import ExecutionContext
from mj.main import create_app
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry


class OpenArgs(BaseModel):
    query: str | None = None


class MockOpenApp(BaseTool):
    name = "system.open_application"
    description = "mock open"
    args_schema = OpenArgs
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT

    def __init__(self) -> None:
        self.executed: list[dict[str, Any]] = []

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.executed.append(arguments)
        return {"application": arguments.get("query"), "pid": os.getpid(), "status": "running"}


def scripted_model(
    *scripts: list[Any], seen: list[Any] | None = None
) -> Callable[..., AsyncIterator[AIStreamEvent]]:
    """A stand-in for `SelfHostedAIAdapter.stream_events` that plays one script per call (and notes each request)."""
    remaining = list(scripts)

    async def play(request: Any, **kwargs: Any) -> AsyncIterator[AIStreamEvent]:
        if seen is not None:
            seen.append(request)
        script = remaining.pop(0)
        for item in script:
            if isinstance(item, BaseException):
                raise item
            yield item

    return play


def legacy_stream(*tokens: str) -> Callable[..., AsyncIterator[str]]:
    async def play(request: Any, **kwargs: Any) -> AsyncIterator[str]:
        for token in tokens:
            yield token

    return play


def make_client(**overrides: Any) -> tuple[TestClient, str]:
    defaults: dict[str, Any] = {
        "APP_NAME": "MJ-WS-LLM",
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "AI_BASE_URL": "http://ai.local/v1",
        "AI_MODEL": "qwen3:14b",
        "AGENT_LLM_ROUTING": "on",
        "AGENT_LLM_ROUTER_TIMEOUT": 2.0,
    }
    settings = Settings(**{**defaults, **overrides})
    app = create_app(settings=settings)
    token = app.state.token_manager.token
    return TestClient(app, headers={"X-MJ-Token": token}), token


def chat(ws: Any, text: str, request_id: str = "req-1", session_id: str = "sess-llm") -> list[dict[str, Any]]:
    """Send one message and collect everything up to and including its RESPONSE_COMPLETE (or ERROR)."""
    ws.send_json(
        {"type": "USER_INPUT", "request_id": request_id, "session_id": session_id, "input_type": "text", "text": text}
    )
    received: list[dict[str, Any]] = []
    while True:
        message = ws.receive_json()
        received.append(message)
        if message.get("type") in ("RESPONSE_COMPLETE", "ERROR"):
            return received


def reply_text(messages: list[dict[str, Any]]) -> str:
    return "".join(m["content"] for m in messages if m.get("type") == "TEXT_DELTA")


def types(messages: list[dict[str, Any]]) -> list[str]:
    return [m.get("type", "") for m in messages]


@pytest.fixture
def mock_tools(monkeypatch: pytest.MonkeyPatch) -> MockOpenApp:
    """Swap the process-wide agent controller for one that only has a mock app launcher."""
    tool = MockOpenApp()
    registry = ToolRegistry()
    registry.register(tool)
    controller = AgentController(
        tool_registry=registry,
        policy_config=AgentPolicyConfig(AGENT_MAX_ITERATIONS=5, AGENT_RUN_TIMEOUT_SECONDS=10.0, AGENT_MAX_RECOVERY_LOOPS=2),
    )
    monkeypatch.setattr("mj.agent.controller._default_agent_controller", controller)
    return tool


def test_a_chat_answer_streams_from_the_model_turn_not_a_second_request(mock_tools: MockOpenApp):
    client, token = make_client()
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=scripted_model([TextDelta("Hello"), TextDelta(" from MJ!")])),
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=AssertionError("the plain stream must not be used")),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "hello")

    assert reply_text(messages) == "Hello from MJ!"
    order = types(messages)
    assert order.index("AGENT_STARTED") < order.index("RESPONSE_START") < order.index("TEXT_DELTA")
    assert order[-1] == "RESPONSE_COMPLETE" and messages[-1]["truncated"] is False


def test_the_answer_is_saved_to_the_conversation(mock_tools: MockOpenApp):
    client, token = make_client()
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=scripted_model([TextDelta("Namaste!")])),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        chat(ws, "hello", session_id="sess-saved")
        history = client.get("/sessions/sess-saved/messages").json()

    assert [(m["role"], m["content"]) for m in history["messages"]] == [("user", "hello"), ("assistant", "Namaste!")]


def test_a_tool_call_runs_and_its_outcome_is_streamed(mock_tools: MockOpenApp):
    client, token = make_client()
    call = ToolCallsReady([AIToolCall(id="c1", name="system__open_application", arguments={"query": "notepad"})])
    with (
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events",
            side_effect=scripted_model([call], [TextDelta("Notepad "), TextDelta("khul gaya.")]),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "notepad kholo", session_id="sess-act")
        history = client.get("/sessions/sess-act/messages").json()

    assert mock_tools.executed == [{"query": "notepad"}]
    assert reply_text(messages) == "Notepad khul gaya."
    order = types(messages)
    assert "AGENT_STEP_STARTED" in order and "AGENT_STEP_COMPLETED" in order
    # The empty message bubble is not opened until there is something to put in it.
    assert order.index("AGENT_STEP_COMPLETED") < order.index("RESPONSE_START") < order.index("TEXT_DELTA")
    assert history["messages"][-1]["content"] == "Notepad khul gaya."


def test_a_model_that_cannot_call_functions_leaves_chat_working_the_old_way(mock_tools: MockOpenApp):
    client, token = make_client()
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=scripted_model([AIToolsUnsupportedException()])),
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=legacy_stream("Old ", "way")),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "hello")

    assert reply_text(messages) == "Old way"
    assert types(messages)[-1] == "RESPONSE_COMPLETE"


def test_with_the_model_path_off_nothing_changes(mock_tools: MockOpenApp):
    client, token = make_client(AGENT_LLM_ROUTING="off")
    with (
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=AssertionError("must not be called")),
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream", side_effect=legacy_stream("as ", "before")),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "hello")

    assert reply_text(messages) == "as before"


def test_an_error_after_the_answer_started_reaches_the_client(mock_tools: MockOpenApp):
    client, token = make_client()
    with (
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events",
            side_effect=scripted_model([TextDelta("Half an ans"), AIEndpointUnreachableException("connection dropped")]),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "hello")

    assert messages[-1]["type"] == "ERROR"
    assert messages[-1]["error"]["code"] == "AI_ENDPOINT_UNREACHABLE"


def test_a_message_after_an_answer_is_served_too(mock_tools: MockOpenApp):
    """The turn's session is released, so the next message on the same session is not refused as a duplicate."""
    client, token = make_client()
    with (
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events",
            side_effect=scripted_model([TextDelta("one")], [TextDelta("two")]),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        first = chat(ws, "first", request_id="r1")
        second = chat(ws, "second", request_id="r2")

    assert (reply_text(first), reply_text(second)) == ("one", "two")


def test_the_provider_chain_is_built_for_every_message_not_once_per_connection(mock_tools: MockOpenApp):
    """A key or provider order changed on the Settings screen must reach a connection that is already open."""
    client, token = make_client()
    built: list[Settings] = []

    def counting(settings: Settings) -> Any:
        built.append(settings)
        return get_ai_provider(settings)

    with (
        patch("mj.api.routes.ws.get_ai_provider", side_effect=counting),
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events",
            side_effect=scripted_model([TextDelta("one")], [TextDelta("two")]),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        chat(ws, "first", request_id="r1")
        chat(ws, "second", request_id="r2")

    assert len(built) == 2


def test_the_next_message_is_told_what_was_done_but_not_shown_the_reply_to_copy(mock_tools: MockOpenApp):
    """A local model that sees a few "X ho gaya" replies starts answering commands in words instead of acting.
    So the reply of an action turn is left out of what the model reads next, and a short note says what was done."""
    client, token = make_client()
    call = ToolCallsReady([AIToolCall(id="c1", name="system__open_application", arguments={"query": "notepad"})])
    requests: list[Any] = []
    with (
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events",
            side_effect=scripted_model([call], [TextDelta("Notepad khul gaya.")], [TextDelta("Bilkul.")], seen=requests),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        chat(ws, "notepad kholo", request_id="r1", session_id="sess-note")
        chat(ws, "shukriya", request_id="r2", session_id="sess-note")

    third = requests[2]  # request 0 chose the tool, 1 worded the result, 2 answered the next message
    shown = [m.content for m in third.messages[1:]]
    assert not any("khul gaya" in text for text in shown)
    assert not any(text.startswith("notepad kholo") for text in shown)  # the command that led to it goes too
    assert shown[-1].startswith("shukriya")
    assert "open application (query=notepad)" in shown[-1]
