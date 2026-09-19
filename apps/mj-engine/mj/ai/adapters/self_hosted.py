"""Self-hosted OpenAI-compatible AI adapter with Tailscale support."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from mj.ai.base import (
    AIHealthStatus,
    AIProvider,
    AIRequest,
    AIResponse,
    ChatMessagePayload,
)
from mj.ai.capabilities import DiscoveredModel, classify_model
from mj.core.config import Settings, get_settings
from mj.core.errors import (
    AIAuthException,
    AIConfigException,
    AIEndpointUnreachableException,
    AIInvalidResponseException,
    AIRequestException,
    AIServerErrorException,
    AITimeoutException,
)
from mj.core.logging import get_logger

logger = get_logger("mj.ai.self_hosted")

# (base_url, model) pairs whose endpoint rejected `reasoning_effort`. Remembered for the life of the
# process, so a model that cannot take the hint costs one failed round trip, once, instead of one per message.
_REASONING_HINT_REJECTED: set[tuple[str, str]] = set()


class SelfHostedAIAdapter(AIProvider):
    """Adapter for connecting to self-hosted LLM endpoints over Tailscale or local networks."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        default_model: str | None = None,
        timeout: int | None = None,
        max_retries: int | None = None,
        client: httpx.AsyncClient | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        settings: Settings = get_settings()
        if base_url is not None:
            self.base_url = base_url.rstrip("/")
        else:
            self.base_url = (settings.AI_BASE_URL or "").rstrip("/")

        if api_key is not None:
            self.api_key = api_key
        else:
            self.api_key = settings.AI_API_KEY

        self.default_model = default_model or settings.AI_MODEL or "qwen3:14b"
        self.timeout = timeout if timeout is not None else settings.AI_TIMEOUT
        self.max_retries = max_retries if max_retries is not None else settings.AI_MAX_RETRIES
        self._custom_client = client
        self.reasoning_effort = (reasoning_effort or "").strip().lower() or None
        """`reasoning_effort` sent with every request ('none' skips a reasoning model's hidden thinking pass).

        None sends nothing. Unlike the other options it is not read from settings here: `get_ai_provider`
        decides it per provider, so an adapter built directly behaves exactly as it always did.
        """
        self.last_stream_finish_reason: str | None = None
        """Finish reason of the most recent ``stream()`` call.

        SSE deltas carry no finish reason until the final chunk, so callers that need to
        know whether a stream was cut off at the token budget read it here after the
        generator is exhausted. Reset at the start of every stream; one adapter instance
        serves one connection at a time.
        """

    def _get_client(self) -> httpx.AsyncClient:
        if self._custom_client:
            return self._custom_client
        return httpx.AsyncClient(timeout=httpx.Timeout(float(self.timeout)))

    def _get_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key and self.api_key.strip():
            headers["Authorization"] = f"Bearer {self.api_key.strip()}"
        return headers

    def _has_versioned_path(self) -> bool:
        # Covers both "/v1" (local gateway, Groq: .../openai/v1) and "/v1beta/openai"
        # (Gemini's OpenAI-compat surface) - either way the base_url already has its
        # own version segment and must not get a second "/v1/" inserted before the route.
        return "/v1" in self.base_url

    def _get_chat_url(self) -> str:
        if not self.base_url:
            raise AIConfigException("AI_BASE_URL is not configured.")

        if self._has_versioned_path():
            return f"{self.base_url}/chat/completions"
        else:
            return f"{self.base_url}/v1/chat/completions"

    def _get_models_url(self) -> str:
        if not self.base_url:
            raise AIConfigException("AI_BASE_URL is not configured.")
        return f"{self.base_url}/models" if self._has_versioned_path() else f"{self.base_url}/v1/models"

    def _normalize_request(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIRequest:
        if isinstance(request, AIRequest):
            return request
        if isinstance(request, str):
            messages = [ChatMessagePayload(role="user", content=request)]
            return AIRequest(
                model=kwargs.get("model") or self.default_model,
                messages=messages,
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens"),
                stream=kwargs.get("stream", False),
            )
        if isinstance(request, list):
            messages = [ChatMessagePayload(role=m.get("role", "user"), content=m.get("content", "")) for m in request]
            return AIRequest(
                model=kwargs.get("model") or self.default_model,
                messages=messages,
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens"),
                stream=kwargs.get("stream", False),
            )
        raise AIRequestException("Invalid request format provided to AI provider.")

    def _build_payload(self, norm_req: AIRequest, *, stream: bool) -> dict[str, Any]:
        """The request body, built in one place so generate() and stream() cannot drift apart.

        They did: stream() used to drop `AIRequest.extra` entirely, so nothing could ever be
        passed through on the streaming path that real chat replies use.
        """
        payload: dict[str, Any] = {
            "model": norm_req.model or self.default_model,
            "messages": [m.model_dump() for m in norm_req.messages],
            "temperature": norm_req.temperature,
        }
        if norm_req.max_tokens:
            payload["max_tokens"] = norm_req.max_tokens
        if norm_req.extra:
            payload.update(norm_req.extra)
        payload["stream"] = stream  # the caller's mode is not something `extra` may flip
        if self._should_send_reasoning_hint(payload, norm_req):
            payload["reasoning_effort"] = self.reasoning_effort
        return payload

    def _should_send_reasoning_hint(self, payload: dict[str, Any], norm_req: AIRequest) -> bool:
        if not self.reasoning_effort or "reasoning_effort" in norm_req.extra:
            return False  # nothing configured, or the caller chose its own value
        return (self.base_url, str(payload["model"])) not in _REASONING_HINT_REJECTED

    def _hint_was_ours(self, payload: dict[str, Any], norm_req: AIRequest) -> bool:
        """Whether `reasoning_effort` in this payload is the adapter's own, not something the caller asked for."""
        return (
            bool(self.reasoning_effort)
            and "reasoning_effort" not in norm_req.extra
            and payload.get("reasoning_effort") == self.reasoning_effort
        )

    def _remember_hint_rejected(self, payload: dict[str, Any], detail: str) -> None:
        _REASONING_HINT_REJECTED.add((self.base_url, str(payload["model"])))
        logger.warning(
            "AI endpoint %s rejected reasoning_effort=%s for model '%s' (%s); retrying without it and "
            "not sending it to this model again.",
            self.base_url,
            self.reasoning_effort,
            payload["model"],
            detail,
        )

    async def generate(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIResponse:
        """Generate response from self-hosted model with bounded retries."""
        norm_req = self._normalize_request(request, **kwargs)
        url = self._get_chat_url()
        headers = self._get_headers()

        payload = self._build_payload(norm_req, stream=False)

        client = self._get_client()
        should_close = self._custom_client is None

        attempt = 0
        last_exception: Exception | None = None

        try:
            while attempt <= self.max_retries:
                attempt += 1
                try:
                    logger.info(
                        "Sending request to self-hosted AI model '%s' (attempt %d/%d)",
                        payload["model"],
                        attempt,
                        self.max_retries + 1,
                    )
                    resp = await client.post(url, json=payload, headers=headers)

                    if resp.status_code in (401, 403):
                        logger.error("AI provider authentication failed (status %d)", resp.status_code)
                        raise AIAuthException("AI provider authentication failed. Check your AI_API_KEY.")

                    if resp.status_code in (400, 422):
                        error_detail = resp.text[:200]
                        if self._hint_was_ours(payload, norm_req):
                            # The one thing this request had that a plain one does not is our own hint,
                            # so try again without it before calling the request bad. Not a failed attempt.
                            self._remember_hint_rejected(payload, error_detail)
                            payload = self._build_payload(norm_req, stream=False)
                            attempt -= 1
                            continue
                        logger.error("AI provider rejected request: %s", error_detail)
                        raise AIRequestException(f"AI provider rejected request: {error_detail}")

                    if resp.status_code >= 500:
                        if attempt <= self.max_retries:
                            logger.warning(
                                "Transient 5xx error from AI endpoint (%d). Retrying...",
                                resp.status_code,
                            )
                            await asyncio.sleep(0.5 * attempt)
                            continue
                        raise AIServerErrorException(
                            f"AI provider server error ({resp.status_code}): {resp.text[:200]}"
                        )

                    if resp.status_code >= 400:
                        error_detail = resp.text[:200]
                        logger.error("AI provider returned unexpected status %d: %s", resp.status_code, error_detail)
                        raise AIRequestException(
                            f"AI provider returned unexpected status {resp.status_code}: {error_detail}"
                        )

                    try:
                        data = resp.json()
                    except Exception as json_err:
                        raise AIInvalidResponseException(
                            f"Failed to parse JSON response from AI provider: {json_err}"
                        ) from json_err

                    choices = data.get("choices")
                    if not choices or not isinstance(choices, list) or len(choices) == 0:
                        raise AIInvalidResponseException("AI provider response missing choices array.")

                    choice = choices[0]
                    message = choice.get("message", {})
                    content = message.get("content") or ""
                    finish_reason = choice.get("finish_reason")
                    model = data.get("model", norm_req.model)
                    usage = data.get("usage")

                    return AIResponse(
                        content=content,
                        model=model,
                        finish_reason=finish_reason,
                        usage=usage,
                        raw_metadata={"id": data.get("id"), "created": data.get("created")},
                    )

                except (httpx.ConnectError, httpx.NetworkError) as net_err:
                    last_exception = net_err
                    logger.warning("Network connection failure to AI endpoint: %s", net_err)
                    if attempt <= self.max_retries:
                        await asyncio.sleep(0.5 * attempt)
                        continue
                    raise AIEndpointUnreachableException(
                        f"Could not connect to AI endpoint ({self.base_url}). Ensure Tailscale/server is active."
                    ) from net_err

                except httpx.TimeoutException as timeout_err:
                    last_exception = timeout_err
                    logger.warning("Request to AI endpoint timed out (%ds)", self.timeout)
                    if attempt <= self.max_retries:
                        await asyncio.sleep(0.5 * attempt)
                        continue
                    raise AITimeoutException(
                        f"AI provider request timed out after {self.timeout} seconds."
                    ) from timeout_err

            if last_exception:
                raise last_exception
            raise AIEndpointUnreachableException("Failed to obtain response after max retries.")

        finally:
            if should_close:
                await client.aclose()

    async def stream(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream tokens from self-hosted model using Server-Sent Events (SSE)."""
        norm_req = self._normalize_request(request, **kwargs)
        url = self._get_chat_url()
        headers = self._get_headers()
        self.last_stream_finish_reason = None

        client = self._get_client()
        should_close = self._custom_client is None

        try:
            # At most twice: with the reasoning hint, then without it if the endpoint refused it. A refusal
            # arrives as an HTTP error before any token, so nothing has been yielded when we go round again.
            for _ in range(2):
                payload = self._build_payload(norm_req, stream=True)
                async with client.stream("POST", url, json=payload, headers=headers) as response:
                    if response.status_code in (400, 422) and self._hint_was_ours(payload, norm_req):
                        await response.aread()
                        self._remember_hint_rejected(payload, response.text[:200])
                        continue
                    if response.status_code in (401, 403):
                        raise AIAuthException("AI provider authentication failed during stream.")
                    if response.status_code >= 400:
                        raise AIRequestException(f"AI provider streaming error ({response.status_code})")

                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        if line.startswith("data: "):
                            data_str = line[6:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk_data = json.loads(data_str)
                                choices = chunk_data.get("choices", [])
                                if choices:
                                    if choices[0].get("finish_reason"):
                                        self.last_stream_finish_reason = choices[0]["finish_reason"]
                                    delta = choices[0].get("delta", {})
                                    token = delta.get("content", "")
                                    if token:
                                        yield token
                            except json.JSONDecodeError:
                                continue
                return
        except (httpx.ConnectError, httpx.NetworkError) as err:
            raise AIEndpointUnreachableException(f"Stream disconnected: {err}") from err
        except httpx.TimeoutException as err:
            raise AITimeoutException("Stream timed out.") from err
        finally:
            if should_close:
                await client.aclose()

    async def _discover(self) -> tuple[AIHealthStatus, list[DiscoveredModel]]:
        """One real `GET /v1/models` probe, producing both the health
        classification and the classified model list from a single
        network round trip.

        `health_check` and `list_models` are kept as separate public
        methods with their existing, independent contracts — each still
        makes its own real call when invoked on its own. This shared
        helper only exists so a caller that genuinely needs *both*
        results at once (`get_model_info`) pays for one real request
        instead of two identical ones back to back.
        """
        if not self.base_url:
            return (
                AIHealthStatus(
                    status="CONFIG_ERROR",
                    reachable=False,
                    details="AI_BASE_URL is not configured.",
                ),
                [],
            )

        client = self._get_client()
        should_close = self._custom_client is None
        headers = self._get_headers()

        try:
            resp = await client.get(self._get_models_url(), headers=headers)
        except (httpx.ConnectError, httpx.NetworkError):
            return (
                AIHealthStatus(
                    status="OFFLINE",
                    reachable=False,
                    details=f"Could not connect to {self.base_url}. Verify Tailscale/server.",
                ),
                [],
            )
        except httpx.TimeoutException:
            return (
                AIHealthStatus(
                    status="TIMEOUT",
                    reachable=False,
                    details="Health check request timed out.",
                ),
                [],
            )
        finally:
            if should_close:
                await client.aclose()

        if resp.status_code in (401, 403):
            return (
                AIHealthStatus(
                    status="AUTH_FAILED",
                    reachable=False,
                    details="Authentication failed (401/403). Check AI_API_KEY.",
                ),
                [],
            )
        if resp.status_code != 200:
            return (
                AIHealthStatus(
                    status="INVALID_RESPONSE",
                    reachable=False,
                    details=f"Unexpected status code {resp.status_code} from probe.",
                ),
                [],
            )

        health = AIHealthStatus(
            status="ONLINE",
            reachable=True,
            model=self.default_model,
            details="AI endpoint operational and reachable.",
        )

        try:
            data = resp.json()
        except (ValueError, TypeError) as err:
            logger.warning("Model discovery: invalid JSON from endpoint (%s) — reporting no real models.", err)
            return health, []

        entries = data.get("data") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return health, []

        models: list[DiscoveredModel] = []
        for entry in entries:
            model_id = entry.get("id") if isinstance(entry, dict) else None
            if isinstance(model_id, str) and model_id:
                models.append(classify_model(model_id))
        return health, models

    async def health_check(self) -> AIHealthStatus:
        """Probe AI endpoint to verify connectivity and readiness."""
        health, _ = await self._discover()
        return health

    async def list_models(self) -> list[DiscoveredModel]:
        """Real, live model discovery — the real listed models, each
        classified for real capabilities (`mj.ai.capabilities`).

        Never raises: a genuinely unreachable/misconfigured endpoint, an
        auth failure, or a malformed reply all honestly return an empty
        list — the same "discovery never blocks or crashes the caller"
        contract `health_check` already holds itself to, just applied to
        the model list instead of the bare up/down status.
        """
        _, models = await self._discover()
        return models

    async def get_model_info(self) -> dict[str, Any]:
        """Return safe model metadata without credentials — including
        the real capability flags this method's own docstring on
        `AIProvider` always promised but never actually populated: the
        real discovered model list, and the real reasoning tier for
        whichever of those is the currently-configured default model.

        Makes exactly one real discovery call (`_discover`) rather than
        probing `health_check` and `list_models` back to back — both
        need the same real `/v1/models` reply, so fetching it twice
        would double this method's real network cost for nothing.
        """
        health, models = await self._discover()
        default_entry = next((m for m in models if m.id == self.default_model), None)
        return {
            "configured": bool(self.base_url),
            "model": self.default_model,
            "status": health.status,
            "reachable": health.reachable,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            "available_models": [m.model_dump() for m in models],
            "capabilities": default_entry.capabilities.model_dump() if default_entry else None,
        }
