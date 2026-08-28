"""Chat API endpoint connecting desktop requests directly to AI provider with persistent history."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.core.config import Settings, get_settings
from mj.core.errors import InvalidRequestException
from mj.nlp import get_nlp_service
from mj.persistence.database import get_db_manager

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
    """Process user message through configured AI provider and persist conversation history."""
    if not payload.text or not payload.text.strip():
        raise InvalidRequestException("Chat text cannot be empty.")

    # 1. NLP Input Normalization & Language Analysis
    nlp_service = get_nlp_service()
    session_id = payload.session_id or "default-session"
    normalized_input = nlp_service.normalize(raw_text=payload.text, session_id=session_id)
    user_text = normalized_input.normalized_text

    db_manager = get_db_manager(settings)

    # ==========================================
    # Transaction 1: Persist User Message & Fetch History
    # ==========================================
    async with db_manager.session() as db:
        from mj.persistence.service import PersistenceService

        service = PersistenceService(db)
        conv = await service.resolve_active_conversation(session_id=session_id)
        conv_id = conv.id

        # Persist user message with NLP metadata
        await service.append_message(
            conversation_id=conv_id,
            role="user",
            content=user_text,
            metadata_json={
                "raw_text": normalized_input.raw_text,
                "language": normalized_input.language.value,
                "is_question": normalized_input.is_question,
                "is_command": normalized_input.is_command,
            },
        )

        # Hydrate bounded recent history (last 10 messages)
        raw_history = await service.get_conversation_history(conversation_id=conv_id, limit=10)

    # Transaction 1 is fully committed & closed before AI network call

    # Build AI context messages from bounded history
    messages_payload = [ChatMessagePayload(role=m.role, content=m.content) for m in raw_history]
    if not messages_payload:
        messages_payload = [ChatMessagePayload(role="user", content=user_text)]

    provider: AIProvider = get_ai_provider(settings)
    ai_req = AIRequest(
        model=settings.AI_MODEL or "qwen3:14b",
        messages=messages_payload,
        temperature=0.7,
        stream=False,
    )

    # ==========================================
    # Remote / Self-Hosted AI Generation (Zero open DB connection)
    # ==========================================
    ai_res = await provider.generate(ai_req)

    # ==========================================
    # Transaction 2: Persist Assistant Message
    # ==========================================
    async with db_manager.session() as db:
        from mj.persistence.service import PersistenceService

        service = PersistenceService(db)
        await service.append_message(
            conversation_id=conv_id,
            role="assistant",
            content=ai_res.content,
        )

    return ChatResponse(
        message=ChatMessageResponse(
            role="assistant",
            content=ai_res.content,
        ),
        model=ai_res.model,
        finish_reason=ai_res.finish_reason,
    )
