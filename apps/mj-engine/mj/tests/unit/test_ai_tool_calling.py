"""Function calling through the OpenAI-style adapter: what goes out, and how calls come back.

Endpoints disagree about the shape of a call. OpenAI streams it in fragments under one index, Ollama
sends it whole, and Gemini's OpenAI layer can put several whole calls under the same index with no id.
These tests pin the request side (tools reach the wire, on both the plain and the streaming path) and
each of those reply shapes, plus the refusals: a model that cannot call functions is remembered and
skipped, and a fallback chain moves on to a candidate that can.
"""

import contextlib
import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from mj.ai.adapters import self_hosted
from mj.ai.adapters.fallback import FallbackAIAdapter
from mj.ai.adapters.self_hosted import SelfHostedAIAdapter, _ToolCallAccumulator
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
from mj.core.errors import (
    AIEndpointUnreachableException,
    AIRequestException,
    AIToolsUnsupportedException,
)

BASE = "http://ai.test/v1"

VOLUME_TOOL = {
    "type": "function",
    "function": {
        "name": "system__volume_control",
        "description": "Control the volume",
        "parameters": {"type": "object", "properties": {"action": {"type": "string"}}},
    },
}


@pytest.fixture(autouse=True)
def _forget_process_wide_memory():
    """Both refusal memories are process-wide by design, so every test starts and ends with them empty."""
    self_hosted._REASONING_HINT_REJECTED.clear()
    self_hosted._TOOLS_UNSUPPORTED.clear()
    yield
    self_hosted._REASONING_HINT_REJECTED.clear()
    self_hosted._TOOLS_UNSUPPORTED.clear()


class FakeEndpoint:
    def __init__(self, responder: Callable[[dict], httpx.Response]) -> None:
        self.bodies: list[dict] = []
        self._responder = responder
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        return self._responder(body)


@contextlib.asynccontextmanager
async def fake_endpoint(responder: Callable[[dict], httpx.Response]) -> AsyncIterator[FakeEndpoint]:
    endpoint = FakeEndpoint(responder)
    try:
        yield endpoint
    finally:
        await endpoint.client.aclose()


def sse(*chunks: dict) -> httpx.Response:
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def delta(**fields: object) -> dict:
    return {"choices": [{"delta": fields}]}


def finish(reason: str) -> dict:
    return {"choices": [{"delta": {}, "finish_reason": reason}]}


def make_adapter(endpoint: FakeEndpoint, effort: str | None = None) -> SelfHostedAIAdapter:
    return SelfHostedAIAdapter(
        base_url=BASE,
        default_model="qwen3:14b",
        timeout=5,
        max_retries=0,
        client=endpoint.client,
        reasoning_effort=effort,
    )


def make_request(model: str = "qwen3:14b", **fields: object) -> AIRequest:
    return AIRequest(
        model=model,
        messages=[ChatMessagePayload(role="user", content="volume badhao")],
        tools=[VOLUME_TOOL],
        tool_choice="auto",
        **fields,
    )


async def collect(adapter: SelfHostedAIAdapter, request: AIRequest) -> list[AIStreamEvent]:
    return [event async for event in adapter.stream_events(request)]


def tool_calls_of(events: list[AIStreamEvent]) -> list[AIToolCall]:
    return [call for event in events if isinstance(event, ToolCallsReady) for call in event.calls]


# ==========================================
# Reassembling calls from a stream
# ==========================================


def feed_all(*deltas: dict) -> list[AIToolCall]:
    accumulator = _ToolCallAccumulator()
    for item in deltas:
        accumulator.feed(item)
    return accumulator.finish()


def test_openai_fragments_under_one_index_become_one_call():
    calls = feed_all(
        {"index": 0, "id": "call_1", "function": {"name": "system__volume_control", "arguments": ""}},
        {"index": 0, "function": {"arguments": '{"action"'}},
        {"index": 0, "function": {"arguments": ': "increase"}'}},
    )

    assert [(c.id, c.name, c.arguments, c.error) for c in calls] == [
        ("call_1", "system__volume_control", {"action": "increase"}, None)
    ]


def test_parallel_openai_calls_are_kept_apart_by_index():
    calls = feed_all(
        {"index": 0, "id": "a", "function": {"name": "one", "arguments": '{"x": 1}'}},
        {"index": 1, "id": "b", "function": {"name": "two", "arguments": '{"y": 2}'}},
    )

    assert [(c.name, c.arguments) for c in calls] == [("one", {"x": 1}), ("two", {"y": 2})]


def test_whole_calls_sharing_one_index_and_no_id_stay_separate():
    """Gemini's OpenAI layer: every parallel call arrives whole, under index 0, without an id."""
    calls = feed_all(
        {"index": 0, "function": {"name": "system__open_application", "arguments": '{"application": "chrome"}'}},
        {"index": 0, "function": {"name": "system__volume_control", "arguments": '{"action": "mute"}'}},
    )

    assert [(c.name, c.arguments) for c in calls] == [
        ("system__open_application", {"application": "chrome"}),
        ("system__volume_control", {"action": "mute"}),
    ]


def test_the_same_function_called_twice_in_a_row_is_two_calls():
    calls = feed_all(
        {"index": 0, "function": {"name": "f", "arguments": '{"n": 1}'}},
        {"index": 0, "function": {"name": "f", "arguments": '{"n": 2}'}},
    )

    assert [c.arguments for c in calls] == [{"n": 1}, {"n": 2}]


def test_a_name_repeated_on_every_fragment_is_still_one_call():
    """Some servers repeat the name with each piece of the arguments."""
    calls = feed_all(
        {"index": 0, "function": {"name": "f", "arguments": '{"na'}},
        {"index": 0, "function": {"name": "f", "arguments": 'me": "x"}'}},
    )

    assert [(c.name, c.arguments) for c in calls] == [("f", {"name": "x"})]


def test_a_call_repeating_its_id_on_each_fragment_is_one_call():
    calls = feed_all(
        {"index": 0, "id": "c1", "function": {"name": "f", "arguments": '{"a":'}},
        {"index": 0, "id": "c1", "function": {"arguments": " 1}"}},
    )

    assert [(c.id, c.arguments) for c in calls] == [("c1", {"a": 1})]


def test_a_missing_index_is_treated_as_zero():
    calls = feed_all({"function": {"name": "f", "arguments": '{"a": 1}'}})

    assert [(c.name, c.arguments) for c in calls] == [("f", {"a": 1})]


def test_arguments_sent_as_an_object_are_accepted():
    calls = feed_all({"index": 0, "function": {"name": "f", "arguments": {"a": 1}}})

    assert calls[0].arguments == {"a": 1} and calls[0].error is None


def test_a_call_with_no_arguments_has_empty_ones():
    calls = feed_all({"index": 0, "id": "c", "function": {"name": "system__get_system_info", "arguments": ""}})

    assert calls[0].arguments == {} and calls[0].error is None


def test_broken_json_is_flagged_not_guessed_at():
    calls = feed_all({"index": 0, "function": {"name": "f", "arguments": '{"a": '}})

    assert calls[0].arguments == {}
    assert calls[0].error is not None and "JSON" in calls[0].error


def test_arguments_that_are_not_an_object_are_flagged():
    calls = feed_all({"index": 0, "function": {"name": "f", "arguments": "[1, 2]"}})

    assert calls[0].error is not None


def test_a_call_that_never_got_a_name_is_dropped():
    assert feed_all({"index": 0, "function": {"arguments": '{"a": 1}'}}) == []


def test_junk_deltas_are_ignored():
    assert feed_all("nonsense", None, 7, {"index": "x", "function": "y"}) == []


# ==========================================
# The request carries the tools
# ==========================================


@pytest.mark.asyncio
async def test_generate_sends_tools_and_tool_choice():
    def answers(body: dict) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    async with fake_endpoint(answers) as endpoint:
        await make_adapter(endpoint).generate(make_request())

    body = endpoint.bodies[0]
    assert body["tools"] == [VOLUME_TOOL]
    assert body["tool_choice"] == "auto"


@pytest.mark.asyncio
async def test_stream_events_sends_tools_and_asks_for_a_stream():
    async with fake_endpoint(lambda body: sse(delta(content="hi"), finish("stop"))) as endpoint:
        await collect(make_adapter(endpoint), make_request())

    body = endpoint.bodies[0]
    assert body["tools"] == [VOLUME_TOOL] and body["stream"] is True


@pytest.mark.asyncio
async def test_a_request_without_tools_sends_neither_field():
    async with fake_endpoint(lambda body: sse(delta(content="hi"), finish("stop"))) as endpoint:
        request = AIRequest(model="qwen3:14b", messages=[ChatMessagePayload(role="user", content="hi")])
        await collect(make_adapter(endpoint), request)

    assert "tools" not in endpoint.bodies[0] and "tool_choice" not in endpoint.bodies[0]


# ==========================================
# Calls come back, from both paths
# ==========================================


@pytest.mark.asyncio
async def test_generate_parses_tool_calls_even_when_the_content_is_null():
    def answers(_body: dict) -> httpx.Response:
        message = {
            "content": None,
            "tool_calls": [
                {
                    "id": "call_9",
                    "type": "function",
                    "function": {"name": "system__volume_control", "arguments": '{"action": "mute"}'},
                }
            ],
        }
        return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": "tool_calls"}]})

    async with fake_endpoint(answers) as endpoint:
        response = await make_adapter(endpoint).generate(make_request())

    assert response.content == ""
    assert response.finish_reason == "tool_calls"
    assert [(c.id, c.name, c.arguments) for c in response.tool_calls] == [
        ("call_9", "system__volume_control", {"action": "mute"})
    ]


@pytest.mark.asyncio
async def test_generate_without_tool_calls_has_an_empty_list():
    async with fake_endpoint(
        lambda _b: httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})
    ) as endpoint:
        response = await make_adapter(endpoint).generate(make_request())

    assert response.tool_calls == [] and response.content == "hello"


@pytest.mark.asyncio
async def test_stream_events_yields_text_first_and_the_calls_last():
    async with fake_endpoint(
        lambda _b: sse(
            delta(content="Sure. "),
            delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "system__volume_control", "arguments": ""}}]),
            delta(tool_calls=[{"index": 0, "function": {"arguments": '{"action": "increase"}'}}]),
            finish("tool_calls"),
        )
    ) as endpoint:
        adapter = make_adapter(endpoint)
        events = await collect(adapter, make_request())

    assert events[0] == TextDelta("Sure. ")
    assert isinstance(events[-1], ToolCallsReady)
    assert [(c.name, c.arguments) for c in events[-1].calls] == [("system__volume_control", {"action": "increase"})]
    assert adapter.last_stream_finish_reason == "tool_calls"


@pytest.mark.asyncio
async def test_a_plain_answer_yields_only_text():
    async with fake_endpoint(lambda _b: sse(delta(content="Hel"), delta(content="lo"), finish("stop"))) as endpoint:
        events = await collect(make_adapter(endpoint), make_request())

    assert events == [TextDelta("Hel"), TextDelta("lo")]


@pytest.mark.asyncio
async def test_plain_stream_drops_calls_and_keeps_the_text():
    """`stream()` is the text-only view of `stream_events()`, unchanged for everything that already uses it."""
    async with fake_endpoint(
        lambda _b: sse(
            delta(content="Hi"),
            delta(tool_calls=[{"index": 0, "id": "c", "function": {"name": "f", "arguments": "{}"}}]),
            finish("tool_calls"),
        )
    ) as endpoint:
        text = [token async for token in make_adapter(endpoint).stream(make_request())]

    assert text == ["Hi"]


@pytest.mark.asyncio
async def test_reasoning_deltas_are_not_shown_as_text():
    """Ollama streams a reasoning model's thinking under a separate key; it is not part of the answer."""
    async with fake_endpoint(
        lambda _b: sse(delta(reasoning="hmm"), delta(content="Done"), finish("stop"))
    ) as endpoint:
        events = await collect(make_adapter(endpoint), make_request())

    assert events == [TextDelta("Done")]


@pytest.mark.asyncio
async def test_the_reasoning_hint_still_travels_with_tools():
    async with fake_endpoint(lambda _b: sse(delta(content="x"), finish("stop"))) as endpoint:
        await collect(make_adapter(endpoint, effort="low"), make_request())

    assert endpoint.bodies[0]["reasoning_effort"] == "low" and endpoint.bodies[0]["tools"]


@pytest.mark.asyncio
async def test_a_rejected_hint_is_retried_and_the_tools_are_kept():
    def answers(body: dict) -> httpx.Response:
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "unknown field: reasoning_effort"}})
        return sse(delta(content="ok"), finish("stop"))

    async with fake_endpoint(answers) as endpoint:
        events = await collect(make_adapter(endpoint, effort="none"), make_request())

    assert events == [TextDelta("ok")]
    assert len(endpoint.bodies) == 2
    assert "reasoning_effort" not in endpoint.bodies[1] and endpoint.bodies[1]["tools"] == [VOLUME_TOOL]


# ==========================================
# A model that cannot call functions
# ==========================================


def ollama_no_tools(_body: dict) -> httpx.Response:
    return httpx.Response(
        400, json={"error": {"message": "registry.ollama.ai/library/tinyllama:latest does not support tools"}}
    )


@pytest.mark.asyncio
async def test_generate_raises_a_tools_unsupported_error():
    async with fake_endpoint(ollama_no_tools) as endpoint:
        with pytest.raises(AIToolsUnsupportedException):
            await make_adapter(endpoint).generate(make_request())


@pytest.mark.asyncio
async def test_stream_events_raises_a_tools_unsupported_error():
    async with fake_endpoint(ollama_no_tools) as endpoint:
        with pytest.raises(AIToolsUnsupportedException):
            await collect(make_adapter(endpoint), make_request())


@pytest.mark.asyncio
async def test_the_refusal_is_remembered_so_the_model_is_not_asked_again():
    async with fake_endpoint(ollama_no_tools) as endpoint:
        adapter = make_adapter(endpoint)
        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, make_request())
        assert len(endpoint.bodies) == 1

        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, make_request())

    assert len(endpoint.bodies) == 1  # the second refusal never went over the wire


@pytest.mark.asyncio
async def test_the_memory_is_per_model_and_only_covers_requests_with_tools():
    async with fake_endpoint(
        lambda body: ollama_no_tools(body) if body.get("tools") else sse(delta(content="hi"), finish("stop"))
    ) as endpoint:
        adapter = make_adapter(endpoint)
        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, make_request())

        plain = AIRequest(model="qwen3:14b", messages=[ChatMessagePayload(role="user", content="hi")])
        assert await collect(adapter, plain) == [TextDelta("hi")]  # the same model still chats
        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, make_request())
        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, make_request())  # remembered for this model
        # A different model on the same server has not been judged.
        other = make_request(model="another-model")
        with pytest.raises(AIToolsUnsupportedException):
            await collect(adapter, other)  # the server refuses it too, but by asking, not by memory

    assert len(endpoint.bodies) == 3  # first refusal, the plain chat, the other model


@pytest.mark.asyncio
async def test_a_400_that_is_not_about_tools_stays_a_plain_request_error():
    async with fake_endpoint(lambda _b: httpx.Response(400, json={"error": {"message": "max_tokens too large"}})) as ep:
        adapter = make_adapter(ep)
        with pytest.raises(AIRequestException) as excinfo:
            await collect(adapter, make_request())

    assert not isinstance(excinfo.value, AIToolsUnsupportedException)
    assert self_hosted._TOOLS_UNSUPPORTED == set()  # and nothing was remembered against the model


@pytest.mark.parametrize(
    "message",
    [
        "registry.ollama.ai/library/gemma:2b does not support tools",
        "auto tool choice requires --enable-auto-tool-choice and --tool-call-parser to be set",
        "Tool calling is not supported with this model",
        "Function calling is not enabled for models/gemini-x",
    ],
)
@pytest.mark.asyncio
async def test_the_usual_ways_of_saying_no_are_recognised(message: str):
    async with fake_endpoint(lambda _b: httpx.Response(400, json={"error": {"message": message}})) as endpoint:
        with pytest.raises(AIToolsUnsupportedException):
            await make_adapter(endpoint).generate(make_request())


# ==========================================
# The base class and the fallback chain
# ==========================================


class TextOnlyProvider(AIProvider):
    """A provider written before function calling existed: it only knows `stream`."""

    async def generate(self, request, **kwargs) -> AIResponse:  # pragma: no cover - unused
        return AIResponse(content="", model="m")

    async def stream(self, request, **kwargs) -> AsyncIterator[str]:
        yield "a"
        yield "b"

    async def health_check(self) -> AIHealthStatus:  # pragma: no cover - unused
        return AIHealthStatus(status="ONLINE", reachable=True)

    async def get_model_info(self) -> dict:  # pragma: no cover - unused
        return {}


@pytest.mark.asyncio
async def test_a_text_only_provider_streams_text_without_tools():
    provider = TextOnlyProvider()
    request = AIRequest(model="m", messages=[ChatMessagePayload(role="user", content="hi")])

    assert [event async for event in provider.stream_events(request)] == [TextDelta("a"), TextDelta("b")]


@pytest.mark.asyncio
async def test_a_text_only_provider_refuses_a_request_that_offers_tools():
    with pytest.raises(AIToolsUnsupportedException):
        await anext(TextOnlyProvider().stream_events(make_request()))


class ScriptedProvider(AIProvider):
    """Yields the given events, or raises the given exception first (or after the events)."""

    def __init__(self, events: list[AIStreamEvent], *, raises: Exception | None = None, after: bool = False) -> None:
        self.default_model = "scripted"
        self._events = events
        self._raises = raises
        self._after = after
        self.calls = 0
        self.last_stream_finish_reason = "stop"

    async def generate(self, request, **kwargs) -> AIResponse:  # pragma: no cover - unused
        return AIResponse(content="", model="m")

    async def stream(self, request, **kwargs) -> AsyncIterator[str]:  # pragma: no cover - unused
        yield ""

    async def stream_events(self, request, **kwargs) -> AsyncIterator[AIStreamEvent]:
        self.calls += 1
        if self._raises and not self._after:
            raise self._raises
        for event in self._events:
            yield event
        if self._raises and self._after:
            raise self._raises

    async def health_check(self) -> AIHealthStatus:  # pragma: no cover - unused
        return AIHealthStatus(status="ONLINE", reachable=True)

    async def get_model_info(self) -> dict:  # pragma: no cover - unused
        return {}


@pytest.mark.asyncio
async def test_the_chain_skips_a_candidate_that_cannot_call_functions():
    call = AIToolCall(id="c", name="system__volume_control", arguments={"action": "mute"})
    first = ScriptedProvider([], raises=AIToolsUnsupportedException())
    second = ScriptedProvider([ToolCallsReady([call])])
    chain = FallbackAIAdapter([("local", first), ("cloud", second)])

    events = [event async for event in chain.stream_events(make_request())]

    assert events == [ToolCallsReady([call])]
    assert (first.calls, second.calls) == (1, 1)


@pytest.mark.asyncio
async def test_the_chain_skips_an_unreachable_candidate_too():
    first = ScriptedProvider([], raises=AIEndpointUnreachableException())
    second = ScriptedProvider([TextDelta("hi")])
    chain = FallbackAIAdapter([("local", first), ("cloud", second)])

    assert [event async for event in chain.stream_events(make_request())] == [TextDelta("hi")]


@pytest.mark.asyncio
async def test_the_chain_does_not_restart_after_output_has_gone_out():
    first = ScriptedProvider([TextDelta("half")], raises=AIEndpointUnreachableException(), after=True)
    second = ScriptedProvider([TextDelta("whole answer")])
    chain = FallbackAIAdapter([("local", first), ("cloud", second)])

    seen: list[AIStreamEvent] = []
    with pytest.raises(AIEndpointUnreachableException):
        async for event in chain.stream_events(make_request()):
            seen.append(event)

    assert seen == [TextDelta("half")] and second.calls == 0


@pytest.mark.asyncio
async def test_when_no_candidate_can_the_last_error_is_raised():
    chain = FallbackAIAdapter(
        [
            ("local", ScriptedProvider([], raises=AIEndpointUnreachableException())),
            ("cloud", ScriptedProvider([], raises=AIToolsUnsupportedException())),
        ]
    )

    with pytest.raises(AIToolsUnsupportedException):
        await anext(chain.stream_events(make_request()))


@pytest.mark.asyncio
async def test_the_chain_reports_the_finish_reason_of_the_candidate_that_answered():
    chain = FallbackAIAdapter([("cloud", ScriptedProvider([TextDelta("x")]))])

    async for _ in chain.stream_events(make_request()):
        pass

    assert chain.last_stream_finish_reason == "stop"


# ==========================================
# Temperature on Gemini 3
# ==========================================

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def _sent_body(base_url: str, model: str) -> dict:
    """The request body an adapter for `base_url` sends for `model` (temperature 0.3 asked for)."""
    adapter = SelfHostedAIAdapter(base_url=base_url, default_model=model, timeout=5, max_retries=0)
    request = AIRequest(model=model, messages=[ChatMessagePayload(role="user", content="hi")], temperature=0.3)
    return adapter._build_payload(request, stream=True)


@pytest.mark.parametrize("model", ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.1-pro-preview", "models/gemini-3.5-flash-lite"])
def test_gemini_3_is_not_sent_a_temperature(model: str):
    """Google: keep it at the default 1.0; lower may loop or degrade. So it is left out, whatever the caller asked."""
    assert "temperature" not in _sent_body(GEMINI_URL, model)


@pytest.mark.parametrize(
    ("base_url", "model"),
    [
        (GEMINI_URL, "gemini-2.5-flash"),  # older Gemini: no such advice
        ("http://gemini-proxy.test/v1", "gemini-3.6-flash"),  # not Google's endpoint
        ("http://ai.test/v1", "qwen3:14b"),
        ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    ],
)
def test_everything_else_still_gets_the_temperature_asked_for(base_url: str, model: str):
    assert _sent_body(base_url, model)["temperature"] == 0.3
