"""AI adapter interfaces and implementations."""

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


def get_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Factory function returning configured AIProvider instance."""
    app_settings = settings or get_settings()
    return SelfHostedAIAdapter(
        base_url=app_settings.AI_BASE_URL,
        api_key=app_settings.AI_API_KEY,
        default_model=app_settings.AI_MODEL,
        timeout=app_settings.AI_TIMEOUT,
        max_retries=app_settings.AI_MAX_RETRIES,
    )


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
