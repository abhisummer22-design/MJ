"""Chat API endpoint connecting desktop requests directly to AI provider."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.core.config import Settings, get_settings
from mj.core.errors import InvalidRequestException

router = APIRouter(tags=["chat"])


def get_current_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


class ChatMessageResponse(BaseModel):
    """Assistant message response schema."""

    role: str = Field(default="assistant", description="Role of the responding entity")
    content: str = Field(..., description="Message text content")


class ChatRequest(BaseModel):
    """Client request schema for /chat."""

    session_id: str = Field(default="default-session", description="Session / conversation identifier")
    input_type: str = Field(default="text", description="Input type: text or voice")
    text: str = Field(..., min_length=1, description="User prompt text")


class ChatResponse(BaseModel):
    """Server response schema for /chat."""

    message: ChatMessageResponse
    model: str = Field(..., description="Model identifier used for generation")
    finish_reason: str | None = Field(default=None, description="Generation finish reason")


@router.post("/chat", response_model=ChatResponse)
async def post_chat(
    payload: ChatRequest,
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> ChatResponse:
    """Process user message through configured AI provider and return normalized response."""
    text = payload.text.strip()
    if not text:
        raise InvalidRequestException("Chat text cannot be empty.")

    provider: AIProvider = get_ai_provider(settings)

    ai_req = AIRequest(
        model=settings.AI_MODEL or "qwen3:14b",
        messages=[ChatMessagePayload(role="user", content=text)],
        temperature=0.7,
        stream=False,
    )

    ai_res = await provider.generate(ai_req)

    return ChatResponse(
        message=ChatMessageResponse(
            role="assistant",
            content=ai_res.content,
        ),
        model=ai_res.model,
        finish_reason=ai_res.finish_reason,
    )
