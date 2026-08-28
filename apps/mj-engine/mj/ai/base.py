"""Base interface definition for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any


class AIProvider(ABC):
    """Abstract interface contract for MJ AI provider adapters.

    Concrete implementations (e.g. OpenAI-compatible adapters over Tailscale or local)
    will implement these methods in later steps.
    """

    @abstractmethod
    async def generate(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        """Generate a complete text/structured response from the model.

        Args:
            prompt: The input prompt string.
            **kwargs: Provider-specific inference parameters.

        Returns:
            Structured dictionary containing model output and token metadata.
        """
        raise NotImplementedError

    @abstractmethod
    async def stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Stream response tokens asynchronously from the model.

        Args:
            prompt: The input prompt string.
            **kwargs: Provider-specific inference parameters.

        Yields:
            Token chunks as strings.
        """
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify connectivity and operational status of the underlying AI endpoint.

        Returns:
            True if the provider is healthy and reachable, False otherwise.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_model_info(self) -> dict[str, Any]:
        """Retrieve model metadata, capability flags, and context limits.

        Returns:
            Dictionary containing model metadata.
        """
        raise NotImplementedError


# Backward-compatible alias
BaseAIProvider = AIProvider
