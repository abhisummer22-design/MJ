"""Base interface definition and schemas for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatMessagePayload(BaseModel):
    """Standard message structure for AI chat requests."""

    role: str = Field(..., description="Message role: user, assistant, system")
    content: str = Field(..., description="Text content of the message")


class AIRequest(BaseModel):
    """Normalized request payload for AI model inference."""

    model: str = Field(..., description="Target model identifier")
    messages: list[ChatMessagePayload] = Field(..., description="List of conversation messages")
    temperature: float = Field(default=0.7, description="Sampling temperature")
    max_tokens: int | None = Field(default=None, description="Maximum tokens to generate")
    stream: bool = Field(default=False, description="Enable streaming mode")
    extra: dict[str, Any] = Field(default_factory=dict, description="Provider-specific options")


class AIResponse(BaseModel):
    """Normalized response payload from AI model inference."""

    content: str = Field(..., description="Generated text content from the assistant")
    model: str = Field(..., description="Model identifier that produced the response")
    finish_reason: str | None = Field(default=None, description="Reason generation finished")
    usage: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Raw token usage statistics from the provider. Kept as Any-valued because "
            "providers vary: some send only integer token counts, others (e.g. Groq) add "
            "float timing fields and nested breakdown objects in the same dict."
        ),
    )
    raw_metadata: dict[str, Any] | None = Field(default=None, description="Raw provider metadata")


class AIHealthStatus(BaseModel):
    """Health and reachability status for AI provider."""

    status: Literal["ONLINE", "OFFLINE", "AUTH_FAILED", "TIMEOUT", "INVALID_RESPONSE", "CONFIG_ERROR"]
    reachable: bool
    model: str | None = None
    details: str | None = None


class AIProvider(ABC):
    """Abstract interface contract for MJ AI provider adapters."""

    @abstractmethod
    async def generate(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AIResponse:
        """Generate a complete text response from the model.

        Args:
            request: AIRequest object, prompt string, or list of message dicts.
            **kwargs: Additional inference overrides.

        Returns:
            Normalized AIResponse object.
        """
        raise NotImplementedError

    @abstractmethod
    async def stream(self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any) -> AsyncIterator[str]:
        """Stream response tokens asynchronously from the model.

        Args:
            request: AIRequest object, prompt string, or list of message dicts.
            **kwargs: Additional inference overrides.

        Yields:
            Token chunks as strings.
        """
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> AIHealthStatus:
        """Verify connectivity and operational status of the underlying AI endpoint.

        Returns:
            AIHealthStatus with reachability and status code.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_model_info(self) -> dict[str, Any]:
        """Retrieve model metadata, capability flags, and context limits safely without secrets."""
        raise NotImplementedError


# Backward-compatible alias
BaseAIProvider = AIProvider
