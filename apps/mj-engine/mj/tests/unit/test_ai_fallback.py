"""Unit tests for FallbackAIAdapter's provider-chain orchestration."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from mj.ai import get_ai_provider
from mj.ai.adapters.fallback import FallbackAIAdapter
from mj.ai.adapters.self_hosted import SelfHostedAIAdapter
from mj.ai.base import AIHealthStatus, AIProvider, AIRequest, AIResponse, ChatMessagePayload
from mj.core.config import Settings
from mj.core.errors import AIAuthException, AIEndpointUnreachableException


class FakeProvider(AIProvider):
    """Test double standing in for a real adapter (self-hosted, Groq, Gemini, ...)."""

    def __init__(
        self,
        reply: str = "ok",
        fail: Exception | None = None,
        fail_after_tokens: list[str] | None = None,
        reachable: bool = True,
    ) -> None:
        self.reply = reply
        self.fail = fail
        self.fail_after_tokens = fail_after_tokens
        self.reachable = reachable
        self.last_stream_finish_reason: str | None = None
        self.calls = 0

    async def generate(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIResponse:
        self.calls += 1
        if self.fail:
            raise self.fail
        return AIResponse(content=self.reply, model="fake-model", finish_reason="stop")

    async def stream(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        self.calls += 1
        if self.fail_after_tokens is not None:
            for token in self.fail_after_tokens:
                yield token
            raise self.fail
        if self.fail:
            raise self.fail
        for token in self.reply.split():
            yield token
        self.last_stream_finish_reason = "stop"

    async def health_check(self) -> AIHealthStatus:
        return AIHealthStatus(status="ONLINE" if self.reachable else "OFFLINE", reachable=self.reachable)

    async def get_model_info(self) -> dict[str, Any]:
        return {"model": "fake-model", "reachable": self.reachable}


@pytest.mark.asyncio
async def test_generate_uses_primary_when_it_succeeds():
    primary = FakeProvider(reply="from primary")
    fallback = FakeProvider(reply="from fallback")
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    resp = await adapter.generate("hi")

    assert resp.content == "from primary"
    assert fallback.calls == 0


@pytest.mark.asyncio
async def test_generate_falls_through_to_next_provider_on_failure():
    primary = FakeProvider(fail=AIEndpointUnreachableException("down"))
    fallback = FakeProvider(reply="from fallback")
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    resp = await adapter.generate("hi")

    assert resp.content == "from fallback"


@pytest.mark.asyncio
async def test_generate_raises_last_error_when_all_providers_fail():
    primary = FakeProvider(fail=AIEndpointUnreachableException("primary down"))
    fallback = FakeProvider(fail=AIAuthException("bad fallback key"))
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    with pytest.raises(AIAuthException):
        await adapter.generate("hi")


@pytest.mark.asyncio
async def test_stream_falls_through_when_failure_is_before_first_token():
    primary = FakeProvider(fail=AIEndpointUnreachableException("down"))
    fallback = FakeProvider(reply="a b c")
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    tokens = [t async for t in adapter.stream("hi")]

    assert tokens == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_stream_does_not_retry_after_yielding_partial_tokens():
    primary = FakeProvider(fail_after_tokens=["partial"], fail=AIEndpointUnreachableException("dropped"))
    fallback = FakeProvider(reply="should not be used")
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    collected = []
    with pytest.raises(AIEndpointUnreachableException):
        async for token in adapter.stream("hi"):
            collected.append(token)

    assert collected == ["partial"]
    assert fallback.calls == 0


class ModelRecordingProvider(FakeProvider):
    """Records the model id each call was actually handed."""

    def __init__(self, default_model: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.default_model = default_model
        self.seen_models: list[str | None] = []

    async def generate(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIResponse:
        self.seen_models.append(request.model if isinstance(request, AIRequest) else None)
        return await super().generate(request, **kwargs)

    async def stream(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        self.seen_models.append(request.model if isinstance(request, AIRequest) else None)
        async for token in super().stream(request, **kwargs):
            yield token


@pytest.mark.asyncio
async def test_generate_retargets_pinned_model_at_each_candidate():
    """Callers pin settings.AI_MODEL, which only exists on the primary - a fallback must be
    called with its own model, not that one, or it 404s on an unknown model name."""
    primary = ModelRecordingProvider("mj-fast", fail=AIEndpointUnreachableException("down"))
    fallback = ModelRecordingProvider("openai/gpt-oss-120b", reply="from fallback")
    adapter = FallbackAIAdapter([("primary", primary), ("groq", fallback)])

    request = AIRequest(model="mj-fast", messages=[ChatMessagePayload(role="user", content="hi")])
    resp = await adapter.generate(request)

    assert resp.content == "from fallback"
    assert primary.seen_models == ["mj-fast"]
    assert fallback.seen_models == ["openai/gpt-oss-120b"]


@pytest.mark.asyncio
async def test_stream_retargets_pinned_model_at_each_candidate():
    primary = ModelRecordingProvider("mj-fast", fail=AIEndpointUnreachableException("down"))
    fallback = ModelRecordingProvider("openai/gpt-oss-120b", reply="a b")
    adapter = FallbackAIAdapter([("primary", primary), ("groq", fallback)])

    request = AIRequest(model="mj-fast", messages=[ChatMessagePayload(role="user", content="hi")])
    tokens = [t async for t in adapter.stream(request)]

    assert tokens == ["a", "b"]
    assert fallback.seen_models == ["openai/gpt-oss-120b"]


@pytest.mark.asyncio
async def test_health_check_returns_first_reachable_provider():
    primary = FakeProvider(reachable=False)
    fallback = FakeProvider(reachable=True)
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    status = await adapter.health_check()

    assert status.reachable is True


@pytest.mark.asyncio
async def test_health_check_returns_primary_status_when_none_reachable():
    primary = FakeProvider(reachable=False)
    fallback = FakeProvider(reachable=False)
    adapter = FallbackAIAdapter([("primary", primary), ("fallback", fallback)])

    status = await adapter.health_check()

    assert status.reachable is False


@pytest.mark.asyncio
async def test_get_model_info_includes_fallback_providers():
    primary = FakeProvider()
    fallback = FakeProvider()
    adapter = FallbackAIAdapter([("primary", primary), ("groq", fallback)])

    info = await adapter.get_model_info()

    assert info["model"] == "fake-model"
    assert info["fallback_providers"] == [{"name": "groq", "model": "fake-model", "reachable": True}]


def test_constructor_rejects_empty_candidate_list():
    with pytest.raises(ValueError):
        FallbackAIAdapter([])


def test_get_ai_provider_returns_plain_adapter_without_fallback_keys():
    settings = Settings(_env_file=None, AI_BASE_URL="http://127.0.0.1:8000/v1", AI_API_KEY="k")

    provider = get_ai_provider(settings)

    assert isinstance(provider, SelfHostedAIAdapter)


def test_get_ai_provider_wraps_in_fallback_when_groq_key_present():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GROQ_API_KEY="gsk_test",
    )

    provider = get_ai_provider(settings)

    assert isinstance(provider, FallbackAIAdapter)
    names = [name for name, _ in provider._candidates]
    assert names == ["primary", "groq"]


def test_get_ai_provider_includes_gemini_after_groq_when_both_configured():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GROQ_API_KEY="gsk_test",
        AI_GEMINI_API_KEY="gemini_test",
    )

    provider = get_ai_provider(settings)

    assert isinstance(provider, FallbackAIAdapter)
    names = [name for name, _ in provider._candidates]
    assert names == ["primary", "groq", "gemini"]


def test_get_ai_provider_honors_custom_provider_order():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GROQ_API_KEY="gsk_test",
        AI_GEMINI_API_KEY="gemini_test",
        AI_PROVIDER_ORDER="gemini,groq,primary",
    )

    provider = get_ai_provider(settings)

    names = [name for name, _ in provider._candidates]
    assert names == ["gemini", "groq", "primary"]


def test_get_ai_provider_order_skips_named_provider_with_no_key():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GEMINI_API_KEY=None,
        AI_PROVIDER_ORDER="gemini,groq,primary",
    )

    provider = get_ai_provider(settings)

    # gemini and groq both skipped (no keys) -> only primary survives -> returned bare
    assert isinstance(provider, SelfHostedAIAdapter)
    assert provider.base_url == "http://127.0.0.1:8000/v1"


def test_get_ai_provider_order_ignores_unknown_names():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GROQ_API_KEY="gsk_test",
        AI_PROVIDER_ORDER="mystery,groq,primary",
    )

    provider = get_ai_provider(settings)

    names = [name for name, _ in provider._candidates]
    assert names == ["groq", "primary"]


def test_get_ai_provider_falls_back_to_primary_when_order_yields_nothing():
    settings = Settings(
        _env_file=None,
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="k",
        AI_GROQ_API_KEY=None,
        AI_GEMINI_API_KEY=None,
        AI_PROVIDER_ORDER="groq,gemini",  # neither has a key, and primary isn't even named
    )

    provider = get_ai_provider(settings)

    assert isinstance(provider, SelfHostedAIAdapter)
