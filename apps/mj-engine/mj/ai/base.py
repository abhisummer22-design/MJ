"""Base interface definition and schemas for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from mj.core.errors import AIToolsUnsupportedException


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
    tools: list[dict[str, Any]] | None = Field(
        default=None,
        description="OpenAI-style function specs the model may call: {'type': 'function', 'function': {...}}",
    )
    tool_choice: str | dict[str, Any] | None = Field(
        default=None,
        description="How the model may use `tools`: 'auto', 'none', 'required' or a specific function",
    )
    extra: dict[str, Any] = Field(default_factory=dict, description="Provider-specific options")


class AIToolCall(BaseModel):
    """One function call the model asked for."""

    id: str = Field(default="", description="Provider-assigned call id, when it gave one")
    name: str = Field(..., description="Function name exactly as the model returned it")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Parsed JSON arguments")
    error: str | None = Field(
        default=None,
        description="Set when the arguments could not be parsed. Such a call must not be executed.",
    )


@dataclass(frozen=True)
class TextDelta:
    """A piece of the model's visible answer."""

    text: str


@dataclass(frozen=True)
class ToolCallsReady:
    """The model finished its turn by asking for these function calls."""

    calls: list[AIToolCall]


AIStreamEvent = TextDelta | ToolCallsReady
"""What `AIProvider.stream_events` yields: text as it arrives, then at most one batch of tool calls."""


class AIResponse(BaseModel):
    """Normalized response payload from AI model inference."""

    content: str = Field(..., description="Generated text content from the assistant")
    model: str = Field(..., description="Model identifier that produced the response")
    finish_reason: str | None = Field(default=None, description="Reason generation finished")
    tool_calls: list[AIToolCall] = Field(default_factory=list, description="Function calls the model asked for")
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

    async def stream_events(
        self, request: AIRequest | str | list[dict[str, Any]], **kwargs: Any
    ) -> AsyncIterator[AIStreamEvent]:
        """Stream the model's answer as text deltas, then any function calls it asked for.

        The default suits a provider with no function calling: it streams plain text, and refuses a
        request that offers tools rather than silently answering as though none had been offered.
        """
        if isinstance(request, AIRequest) and request.tools:
            raise AIToolsUnsupportedException(f"{type(self).__name__} does not support tool calling.")
        async for token in self.stream(request, **kwargs):
            yield TextDelta(token)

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
