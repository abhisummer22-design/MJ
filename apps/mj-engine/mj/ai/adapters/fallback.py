"""Fallback AI adapter - tries a list of providers in order, first success wins."""

from collections.abc import AsyncIterator
from typing import Any

from mj.ai.base import AIHealthStatus, AIProvider, AIRequest, AIResponse, AIStreamEvent
from mj.core.errors import AIEndpointUnreachableException, AIException
from mj.core.logging import get_logger

logger = get_logger("mj.ai.fallback")


class FallbackAIAdapter(AIProvider):
    """Wraps an ordered list of named `AIProvider` instances.

    `generate`/`stream`/`health_check` try each candidate in order and use the
    first one that works. Meant for a primary self-hosted endpoint that isn't
    always running, backed by cloud providers (Groq, Gemini, ...) so a single
    down local server doesn't take the whole assistant offline.
    """

    def __init__(self, candidates: list[tuple[str, AIProvider]]) -> None:
        if not candidates:
            raise ValueError("FallbackAIAdapter requires at least one candidate provider.")
        self._candidates = candidates
        self.last_stream_finish_reason: str | None = None

    @staticmethod
    def _request_for(
        provider: AIProvider, request: AIRequest | str | list[dict[str, Any]]
    ) -> AIRequest | str | list[dict[str, Any]]:
        """Retarget a pinned model id at the candidate actually being called.

        Model ids are provider-scoped. Callers build their request from
        `settings.AI_MODEL`, which names a model on the self-hosted gateway only -
        sending that same id to Groq or Gemini is a 404, so the whole chain would
        fail on a name mismatch rather than on real availability. Each candidate
        gets its own configured model instead.
        """
        default_model = getattr(provider, "default_model", None)
        if isinstance(request, AIRequest) and default_model:
            return request.model_copy(update={"model": default_model})
        return request

    async def generate(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIResponse:
        last_exc: Exception | None = None
        for name, provider in self._candidates:
            try:
                return await provider.generate(self._request_for(provider, request), **kwargs)
            except AIException as exc:
                last_exc = exc
                logger.warning("AI provider '%s' failed (%s); trying next fallback.", name, exc)
                continue
        raise last_exc or AIEndpointUnreachableException("All configured AI providers are unreachable.")

    async def stream(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        last_exc: Exception | None = None
        for name, provider in self._candidates:
            yielded = False
            try:
                async for token in provider.stream(self._request_for(provider, request), **kwargs):
                    yielded = True
                    yield token
                self.last_stream_finish_reason = getattr(provider, "last_stream_finish_reason", None)
                return
            except AIException as exc:
                last_exc = exc
                if yielded:
                    # Already sent partial output to the client under this provider's name -
                    # restarting on another provider now would duplicate/garble the response,
                    # so surface the failure instead of silently retrying elsewhere.
                    logger.error("AI provider '%s' failed mid-stream after yielding tokens.", name)
                    raise
                logger.warning("AI provider '%s' unavailable (%s); trying next fallback.", name, exc)
                continue
        raise last_exc or AIEndpointUnreachableException("All configured AI providers are unreachable.")

    async def stream_events(
        self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any
    ) -> AsyncIterator[AIStreamEvent]:
        """`stream`, but reporting function calls as well as text.

        A candidate that cannot do function calling (or is down) is skipped exactly like an unreachable one,
        as long as it has not yet said anything: the next candidate may well be able to.
        """
        last_exc: Exception | None = None
        for name, provider in self._candidates:
            yielded = False
            try:
                async for event in provider.stream_events(self._request_for(provider, request), **kwargs):
                    yielded = True
                    yield event
                self.last_stream_finish_reason = getattr(provider, "last_stream_finish_reason", None)
                return
            except AIException as exc:
                last_exc = exc
                if yielded:
                    logger.error("AI provider '%s' failed mid-stream after yielding output.", name)
                    raise
                logger.warning("AI provider '%s' unavailable (%s); trying next fallback.", name, exc)
                continue
        raise last_exc or AIEndpointUnreachableException("All configured AI providers are unreachable.")

    async def health_check(self) -> AIHealthStatus:
        first_status: AIHealthStatus | None = None
        for _name, provider in self._candidates:
            status = await provider.health_check()
            if first_status is None:
                first_status = status
            if status.reachable:
                return status
        assert first_status is not None  # constructor guarantees >= 1 candidate
        return first_status

    async def get_model_info(self) -> dict[str, Any]:
        _primary_name, primary = self._candidates[0]
        info = await primary.get_model_info()
        info["fallback_providers"] = [
            {"name": name, **(await provider.get_model_info())} for name, provider in self._candidates[1:]
        ]
        return info
