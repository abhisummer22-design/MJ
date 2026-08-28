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
    "AIHealthStatus",
    "AIProvider",
    "AIRequest",
    "AIResponse",
    "BaseAIProvider",
    "ChatMessagePayload",
    "SelfHostedAIAdapter",
    "get_ai_provider",
]
