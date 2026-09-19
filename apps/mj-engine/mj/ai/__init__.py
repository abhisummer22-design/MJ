"""AI adapter interfaces and implementations."""

from mj.ai.adapters.fallback import FallbackAIAdapter
from mj.ai.adapters.self_hosted import SelfHostedAIAdapter
from mj.ai.base import (
    AIHealthStatus,
    AIProvider,
    AIRequest,
    AIResponse,
    BaseAIProvider,
    ChatMessagePayload,
)
from mj.ai.capabilities import (
    CapabilityLevel,
    DiscoveredModel,
    ModelCapabilities,
    classify_model,
    is_known_reasoning_model,
    reasoning_level,
)
from mj.ai.prompt import (
    MJ_IDENTITY_NAME,
    MJ_SYSTEM_PROMPT,
    build_chat_messages,
    build_system_prompt,
)
from mj.ai.response_guard import (
    StreamTextFilter,
    is_renderable,
    is_truncated,
    sanitize_ai_text,
)
from mj.core.config import Settings, get_settings

_DEFAULT_PROVIDER_ORDER = ("primary", "groq", "gemini")


def _build_candidate(name: str, app_settings: Settings, timeout: int) -> AIProvider | None:
    """Build the named provider's adapter, or None if it has no key configured.

    'primary' has no such gate - it's always buildable, matching its existing
    behavior of being usable even with an empty AI_API_KEY (some self-hosted
    setups don't require one).
    """
    if name == "primary":
        return SelfHostedAIAdapter(
            base_url=app_settings.AI_BASE_URL,
            api_key=app_settings.AI_API_KEY,
            default_model=app_settings.AI_MODEL,
            timeout=timeout,
            max_retries=app_settings.AI_MAX_RETRIES,
            reasoning_effort=app_settings.reasoning_effort_for("primary"),
        )
    if name == "groq":
        if not (app_settings.AI_GROQ_API_KEY and app_settings.AI_GROQ_API_KEY.strip()):
            return None
        return SelfHostedAIAdapter(
            base_url=app_settings.AI_GROQ_BASE_URL,
            api_key=app_settings.AI_GROQ_API_KEY,
            default_model=app_settings.AI_GROQ_MODEL,
            timeout=timeout,
            max_retries=app_settings.AI_MAX_RETRIES,
            reasoning_effort=app_settings.reasoning_effort_for("groq"),
        )
    if name == "gemini":
        if not (app_settings.AI_GEMINI_API_KEY and app_settings.AI_GEMINI_API_KEY.strip()):
            return None
        return SelfHostedAIAdapter(
            base_url=app_settings.AI_GEMINI_BASE_URL,
            api_key=app_settings.AI_GEMINI_API_KEY,
            default_model=app_settings.AI_GEMINI_MODEL,
            timeout=timeout,
            max_retries=app_settings.AI_MAX_RETRIES,
            reasoning_effort=app_settings.reasoning_effort_for("gemini"),
        )
    return None  # unrecognized name in AI_PROVIDER_ORDER - ignored rather than failing


def get_ai_provider(settings: Settings | None = None, *, timeout_override: int | None = None) -> AIProvider:
    """Factory function returning configured AIProvider instance.

    Builds providers in `AI_PROVIDER_ORDER` (default: primary, groq, gemini),
    skipping any cloud provider with no API key configured. If only one
    candidate ends up buildable, returns it directly - existing single-provider
    behavior unchanged when no fallback is configured.

    `timeout_override` replaces every candidate's timeout (e.g. a fast status
    probe) without touching the configured retry count.
    """
    app_settings = settings or get_settings()
    timeout = timeout_override if timeout_override is not None else app_settings.AI_TIMEOUT

    order = [name.strip().lower() for name in app_settings.AI_PROVIDER_ORDER.split(",") if name.strip()]
    if not order:
        order = list(_DEFAULT_PROVIDER_ORDER)

    candidates: list[tuple[str, AIProvider]] = []
    for name in order:
        adapter = _build_candidate(name, app_settings, timeout)
        if adapter is not None:
            candidates.append((name, adapter))

    if not candidates:
        # Every named provider was either unrecognized or missing its key - fall back to
        # the primary slot so callers always get a usable (if unconfigured) provider.
        candidates.append(("primary", _build_candidate("primary", app_settings, timeout)))

    if len(candidates) == 1:
        return candidates[0][1]
    return FallbackAIAdapter(candidates)


__all__ = [
    "MJ_IDENTITY_NAME",
    "MJ_SYSTEM_PROMPT",
    "AIHealthStatus",
    "AIProvider",
    "AIRequest",
    "AIResponse",
    "BaseAIProvider",
    "CapabilityLevel",
    "ChatMessagePayload",
    "DiscoveredModel",
    "FallbackAIAdapter",
    "ModelCapabilities",
    "SelfHostedAIAdapter",
    "StreamTextFilter",
    "build_chat_messages",
    "build_system_prompt",
    "classify_model",
    "get_ai_provider",
    "is_known_reasoning_model",
    "is_renderable",
    "is_truncated",
    "reasoning_level",
    "sanitize_ai_text",
]
