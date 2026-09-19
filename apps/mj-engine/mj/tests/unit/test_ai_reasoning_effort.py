"""reasoning_effort: asking a reasoning model to skip its hidden thinking pass.

Measured against a real Ollama (qwen3:14b) on the same OpenAI-style endpoint MJ uses: a one-line
reply took ~5s by default and ~0.5s with reasoning_effort="none" (`think: false` and `/no_think`
did nothing on that route). These tests pin the request side of that: the hint goes out on both the
streaming and the plain path, a caller's own value wins, and an endpoint that refuses the hint is
retried without it, once, instead of turning every message into an error.
"""

import contextlib
import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from mj.ai import get_ai_provider
from mj.ai.adapters import self_hosted
from mj.ai.adapters.fallback import FallbackAIAdapter
from mj.ai.adapters.self_hosted import SelfHostedAIAdapter
from mj.ai.base import AIRequest, ChatMessagePayload
from mj.core.config import Settings
from mj.core.errors import AIRequestException

BASE = "http://ai.test/v1"


@pytest.fixture(autouse=True)
def _forget_rejected_hints():
    """The refusal memory is process-wide by design, so every test starts and ends with it empty."""
    self_hosted._REASONING_HINT_REJECTED.clear()
    yield
    self_hosted._REASONING_HINT_REJECTED.clear()


class FakeEndpoint:
    """A stand-in AI server: records every request body and answers with `responder(body)`."""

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


def answers(body: dict) -> httpx.Response:
    """A well-behaved endpoint: plain JSON, or server-sent events when the request asked to stream."""
    if body.get("stream"):
        events = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n" for t in ("Hel", "lo"))
        return httpx.Response(
            200, content=(events + "data: [DONE]\n\n").encode(), headers={"content-type": "text/event-stream"}
        )
    return httpx.Response(
        200, json={"model": body["model"], "choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}]}
    )


def refuses_the_hint(body: dict) -> httpx.Response:
    """An endpoint whose model cannot take reasoning_effort: 400 if it is present, fine without it."""
    if "reasoning_effort" in body:
        return httpx.Response(400, json={"error": {"message": "unknown field: reasoning_effort"}})
    return answers(body)


def always_400(_body: dict) -> httpx.Response:
    return httpx.Response(400, json={"error": {"message": "bad request"}})


def make_request(model: str = "qwen3:14b", **extra: object) -> AIRequest:
    return AIRequest(model=model, messages=[ChatMessagePayload(role="user", content="hi")], extra=dict(extra))


def make_adapter(endpoint: FakeEndpoint, effort: str | None = "none") -> SelfHostedAIAdapter:
    return SelfHostedAIAdapter(
        base_url=BASE,
        default_model="qwen3:14b",
        timeout=5,
        max_retries=0,
        client=endpoint.client,
        reasoning_effort=effort,
    )


async def streamed_text(adapter: SelfHostedAIAdapter, request: AIRequest) -> str:
    return "".join([token async for token in adapter.stream(request)])


# ==========================================
# The hint goes out
# ==========================================


@pytest.mark.asyncio
async def test_generate_sends_the_configured_reasoning_effort():
    async with fake_endpoint(answers) as endpoint:
        response = await make_adapter(endpoint).generate(make_request())

    assert response.content == "Hello"
    assert endpoint.bodies[0]["reasoning_effort"] == "none"
    assert endpoint.bodies[0]["stream"] is False


@pytest.mark.asyncio
async def test_stream_sends_the_configured_reasoning_effort():
    async with fake_endpoint(answers) as endpoint:
        text = await streamed_text(make_adapter(endpoint), make_request())

    assert text == "Hello"
    assert endpoint.bodies[0]["reasoning_effort"] == "none"
    assert endpoint.bodies[0]["stream"] is True


@pytest.mark.asyncio
async def test_the_effort_is_normalised():
    async with fake_endpoint(answers) as endpoint:
        await make_adapter(endpoint, effort="  LOW ").generate(make_request())

    assert endpoint.bodies[0]["reasoning_effort"] == "low"


@pytest.mark.asyncio
@pytest.mark.parametrize("effort", [None, "", "   "])
async def test_nothing_is_added_when_no_effort_is_configured(effort):
    async with fake_endpoint(answers) as endpoint:
        adapter = make_adapter(endpoint, effort=effort)
        await adapter.generate(make_request())
        await streamed_text(adapter, make_request())

    assert len(endpoint.bodies) == 2
    assert all("reasoning_effort" not in body for body in endpoint.bodies)


# ==========================================
# A caller's own value wins, and stream() honours `extra` at all
# ==========================================


@pytest.mark.asyncio
async def test_a_callers_own_reasoning_effort_wins():
    async with fake_endpoint(answers) as endpoint:
        adapter = make_adapter(endpoint, effort="none")
        await adapter.generate(make_request(reasoning_effort="high"))
        await streamed_text(adapter, make_request(reasoning_effort="high"))

    assert [body["reasoning_effort"] for body in endpoint.bodies] == ["high", "high"]


@pytest.mark.asyncio
async def test_a_refusal_of_the_callers_own_value_is_an_error_not_a_silent_retry():
    async with fake_endpoint(refuses_the_hint) as endpoint:
        with pytest.raises(AIRequestException):
            await make_adapter(endpoint).generate(make_request(reasoning_effort="high"))

    assert len(endpoint.bodies) == 1


@pytest.mark.asyncio
async def test_stream_passes_extra_through():
    """It used to drop `AIRequest.extra` entirely, which is the path real chat replies take."""
    async with fake_endpoint(answers) as endpoint:
        await streamed_text(make_adapter(endpoint, effort=None), make_request(top_p=0.5))

    assert endpoint.bodies[0]["top_p"] == 0.5


@pytest.mark.asyncio
async def test_extra_cannot_flip_the_streaming_mode():
    async with fake_endpoint(answers) as endpoint:
        adapter = make_adapter(endpoint, effort=None)
        await streamed_text(adapter, make_request(stream=False))
        await adapter.generate(make_request(stream=True))

    assert [body["stream"] for body in endpoint.bodies] == [True, False]


# ==========================================
# An endpoint that refuses the hint
# ==========================================


@pytest.mark.asyncio
async def test_generate_retries_once_without_the_hint_and_then_stops_sending_it():
    async with fake_endpoint(refuses_the_hint) as endpoint:
        adapter = make_adapter(endpoint)  # max_retries=0: the retry must not cost an attempt
        first = await adapter.generate(make_request())
        second = await adapter.generate(make_request())

    assert first.content == second.content == "Hello"
    assert ["reasoning_effort" in body for body in endpoint.bodies] == [True, False, False]


@pytest.mark.asyncio
async def test_stream_retries_once_without_the_hint_and_then_stops_sending_it():
    async with fake_endpoint(refuses_the_hint) as endpoint:
        adapter = make_adapter(endpoint)
        first = await streamed_text(adapter, make_request())
        second = await streamed_text(adapter, make_request())

    assert first == second == "Hello"
    assert ["reasoning_effort" in body for body in endpoint.bodies] == [True, False, False]


@pytest.mark.asyncio
async def test_a_refusal_is_remembered_per_model_not_per_endpoint():
    async with fake_endpoint(refuses_the_hint) as endpoint:
        adapter = make_adapter(endpoint)
        await adapter.generate(make_request(model="no-thinking-model"))
        await adapter.generate(make_request(model="another-model"))

    # The second model is still offered the hint (and refuses it too, so it costs its own retry).
    assert [(b["model"], "reasoning_effort" in b) for b in endpoint.bodies] == [
        ("no-thinking-model", True),
        ("no-thinking-model", False),
        ("another-model", True),
        ("another-model", False),
    ]


@pytest.mark.asyncio
async def test_a_genuinely_bad_request_still_fails():
    async with fake_endpoint(always_400) as endpoint:
        with pytest.raises(AIRequestException):
            await make_adapter(endpoint, effort=None).generate(make_request())
        with pytest.raises(AIRequestException):
            await streamed_text(make_adapter(endpoint, effort=None), make_request())

    assert len(endpoint.bodies) == 2  # no retry loop when there was no hint to blame


@pytest.mark.asyncio
async def test_a_request_that_fails_with_and_without_the_hint_is_reported_after_one_retry():
    async with fake_endpoint(always_400) as endpoint:
        with pytest.raises(AIRequestException):
            await make_adapter(endpoint).generate(make_request())

    assert ["reasoning_effort" in body for body in endpoint.bodies] == [True, False]


# ==========================================
# Where the value comes from
# ==========================================


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_the_local_model_skips_thinking_and_the_cloud_ones_ask_for_the_least_they_accept():
    """Gemini 3 cannot turn thinking off and its OpenAI layer refuses "none" for it; Groq's gpt-oss has no "none"
    either. Both take "low", and asking for that costs no failed round trip the first time."""
    s = settings()

    assert [s.reasoning_effort_for(name) for name in ("primary", "groq", "gemini")] == ["none", "low", "low"]


def test_a_provider_setting_wins_and_empty_means_send_that_provider_nothing():
    s = settings(AI_REASONING_EFFORT="none", AI_GROQ_REASONING_EFFORT="low", AI_GEMINI_REASONING_EFFORT="")

    assert s.reasoning_effort_for("primary") == "none"
    assert s.reasoning_effort_for("groq") == "low"
    assert s.reasoning_effort_for("gemini") is None


def test_an_empty_global_setting_sends_nothing_and_is_normalised():
    assert settings(AI_REASONING_EFFORT="").reasoning_effort_for("primary") is None
    assert settings(AI_REASONING_EFFORT=" Low ").reasoning_effort_for("primary") == "low"


def test_the_provider_factory_hands_each_provider_its_own_value():
    s = settings(
        AI_BASE_URL=BASE,
        AI_GROQ_API_KEY="groq-key",
        AI_GEMINI_API_KEY="gemini-key",
        AI_REASONING_EFFORT="none",
        AI_GROQ_REASONING_EFFORT="medium",
        AI_GEMINI_REASONING_EFFORT="minimal",
    )

    provider = get_ai_provider(s)

    assert isinstance(provider, FallbackAIAdapter)
    efforts = {name: adapter.reasoning_effort for name, adapter in provider._candidates}
    assert efforts == {"primary": "none", "groq": "medium", "gemini": "minimal"}


def test_the_provider_factory_uses_the_cloud_defaults_when_nothing_is_set():
    s = settings(AI_BASE_URL=BASE, AI_GEMINI_API_KEY="gemini-key", AI_PROVIDER_ORDER="gemini,primary")

    provider = get_ai_provider(s)

    assert isinstance(provider, FallbackAIAdapter)
    assert [(name, adapter.reasoning_effort) for name, adapter in provider._candidates] == [
        ("gemini", "low"),
        ("primary", "none"),
    ]


def test_a_single_provider_is_returned_directly_with_its_value():
    provider = get_ai_provider(settings(AI_BASE_URL=BASE, AI_REASONING_EFFORT="minimal"))

    assert isinstance(provider, SelfHostedAIAdapter)
    assert provider.reasoning_effort == "minimal"
