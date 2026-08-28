"""Base interface definition for AI providers."""

from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseAIProvider(ABC):
    """Abstract base class for MJ AI provider adapters.

    Future implementations will connect to self-hosted models or OpenAI-compatible
    endpoints over Tailscale or local networks.
    """

    @abstractmethod
    async def generate_response(self, prompt: str, **kwargs: Any) -> Dict[str, Any]:
        """Generate a response from the underlying model provider.

        Args:
            prompt: The input prompt text.
            **kwargs: Additional provider-specific parameters.

        Returns:
            Structured response dictionary.
        """
        raise NotImplementedError
