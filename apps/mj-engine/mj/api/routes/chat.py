"""Chat API endpoint connecting desktop requests directly to AI provider with persistent history."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.ai.prompt import build_chat_messages
from mj.ai.response_guard import is_truncated, sanitize_ai_text
from mj.context import get_context_manager
from mj.core.config import Settings, get_settings
from mj.core.errors import AIInvalidResponseException, InvalidRequestException
from mj.core.session_logger import log_session_activity
from mj.documents.prompt import attach_passages
from mj.documents.turn import run_turn_documents
from mj.entities import get_entity_service
from mj.memory import MemorySaveOutcome, run_turn_memory
from mj.nlp import get_nlp_service
from mj.nlp.command_matcher import is_clear_chat_command
from mj.persistence.database import get_db_manager
from mj.security.auth import require_auth
from mj.working_context import get_working_context_manager

logger = logging.getLogger("mj.chat")
router = APIRouter(tags=["chat"], dependencies=[Depends(require_auth)])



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
    truncated: bool = Field(
        default=False,
        description="True when the provider stopped generation at the token budget",
    )
    memory: MemorySaveOutcome | None = Field(
        default=None,
        description=(
            "What became of the memory this turn tried to keep. Present so a caller can tell a memory "
            "that was stored from one that was declined, and a memory store that is broken from a turn "
            "with nothing to remember. `error` is set only for a real failure."
        ),
    )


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

    log_session_activity(
        session_id=session_id,
        event="CHAT_MESSAGE_RECEIVED",
        details=f"input_type={payload.input_type} text_len={len(user_text)}",
    )

    # 2. Conversational Context & Reference Tracking (Step 1.3)
    context_manager = get_context_manager()
    conv_context, references = context_manager.record_user_turn(
        session_id=session_id,
        normalized_input=normalized_input,
    )

    # 3. Entity Extraction & Resolution (Step 1.4)
    entity_service = get_entity_service()
    resolved_request = entity_service.resolve_request(
        normalized_input=normalized_input,
        context=conv_context,
        references=references,
    )

    # 4. Short-Term Working Context Synthesis (Step 1.5)
    working_context_manager = get_working_context_manager()
    working_context_manager.update(
        session_id=session_id,
        resolved_request=resolved_request,
        conversation_context=conv_context,
    )

    # 4.5. Intercept System / Local Commands (e.g. clear chat) before persistence and AI provider
    if is_clear_chat_command(user_text):
        db_manager = get_db_manager(settings)
        try:
            async with db_manager.session() as db:
                from mj.persistence.service import PersistenceService

                service = PersistenceService(db)
                await service.clear_session_messages(session_id=session_id)
        except Exception:
            logger.exception("Failed to clear messages from database for session %s", session_id)

        context_manager.clear_context(session_id)
        working_context_manager.clear(session_id)

        return ChatResponse(
            message=ChatMessageResponse(role="assistant", content="Chat history cleared."),
            model="system",
            finish_reason="stop",
            truncated=False,
        )

    db_manager = get_db_manager(settings)

    # ==========================================
    # Transaction 1: Persist User Message & Fetch History
    # ==========================================

    async with db_manager.session() as db:
        from mj.memory.extractor import previous_user_message
        from mj.persistence.service import PersistenceService
        from mj.preferences import load_preferences

        preferences = await load_preferences(db)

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

        # Hydrate the most recent turns, ending with the message just received
        raw_history = await service.get_recent_conversation_history(
            conversation_id=conv_id,
            limit=settings.AI_HISTORY_LIMIT,
        )
        # A "remember this" with nothing else in it means what the user said just before it.
        previous_text = previous_user_message(raw_history)

    # Transaction 1 is fully committed & closed before AI network call

    # ==========================================
    # Transaction 1b: Long-Term Memory
    # ==========================================
    #
    # Its own transaction, deliberately. The save used to share the transaction above, so a memory
    # store that raised took the user's own message down with it and the turn was lost. What MJ
    # remembers is an aid to the reply, not a condition of the user's turn being recorded - so a
    # failure here is reported in the response and the logs, and the reply goes out without memory
    # context rather than not at all.
    async with db_manager.session() as memory_db:
        memory_outcome, memory_context = await run_turn_memory(
            text=user_text,
            previous_text=previous_text,
            capture_enabled=preferences.memory_capture_enabled,
            db=memory_db,
        )

    # Same shape and the same reason as the memory block above: its own transaction, and a failure
    # costs the reply its reference passages rather than the reply. It also reads nothing from the
    # conversation and deletes nothing, so `clear chat` cannot reach it.
    async with db_manager.session() as document_db:
        document_outcome, document_context = await run_turn_documents(
            text=user_text,
            db=document_db,
            settings=settings,
        )

    if document_outcome.failed:
        logger.error(
            "Document retrieval failed for this turn; replying without it: status=%s error=%s",
            document_outcome.status,
            document_outcome.error,
        )

    if memory_outcome.failed:
        logger.error(
            "Long-term memory failed for this turn; replying without it: status=%s error=%s",
            memory_outcome.status,
            memory_outcome.error,
        )
    log_session_activity(
        session_id=session_id,
        event="MEMORY_CAPTURE",
        details=f"status={memory_outcome.status} memory_id={memory_outcome.memory_id} failed={memory_outcome.failed}",
    )

    # 5. Route Execution through AgentController
    from mj.agent.controller import get_default_agent_controller
    from mj.agent.models import AgentStatus

    agent_controller = get_default_agent_controller()
    agent_result = await agent_controller.handle_user_request(
        user_input=user_text,
        session_id=session_id,
        conversation_id=conv_id,
        normalized_input=normalized_input,
        resolved_request=resolved_request,
        conversation_context=conv_context,
        working_context=working_context_manager.get(session_id),
    )

    assistant_text: str = ""
    finish_reason: str | None = "stop"
    # Which model actually produced the reply - a fallback provider answers with its own
    # model, not the configured AI_MODEL, so this is only known after the call returns.
    answering_model: str = settings.AI_MODEL or "qwen3:14b"

    if agent_result.status == AgentStatus.COMPLETED and not agent_result.task_id:
        # Conversational / informational request: generate through LLM provider
        history_payload = [ChatMessagePayload(role=m.role, content=m.content) for m in raw_history]
        messages_payload = build_chat_messages(
            history_payload,
            fallback_user_text=user_text,
            memory_context=memory_context,
            preferences=preferences,
            document_context=document_context,
        )
        # The system prompt now carries the rule for reading retrieved passages; this puts the
        # passages themselves on the message being answered, which is the same split the WebSocket
        # turn uses via `attach_passages`.
        messages_payload = attach_passages(messages_payload, document_context)

        provider: AIProvider = get_ai_provider(settings)
        ai_req = AIRequest(
            model=settings.AI_MODEL or "qwen3:14b",
            messages=messages_payload,
            temperature=0.7,
            max_tokens=settings.AI_MAX_TOKENS,
            stream=False,
        )
        ai_res = await provider.generate(ai_req)
        assistant_text = sanitize_ai_text(ai_res.content)
        if not assistant_text:
            raise AIInvalidResponseException("AI provider returned no usable content for this request.")
        finish_reason = ai_res.finish_reason
        answering_model = ai_res.model or answering_model
    elif agent_result.status == AgentStatus.WAITING_CONFIRMATION:
        assistant_text = f"Action requires your confirmation: {agent_result.summary}"
    elif agent_result.status in (AgentStatus.ABORTED, AgentStatus.FAILED):
        assistant_text = f"Action stopped: {agent_result.summary}"
    else:
        assistant_text = agent_result.summary

    if not assistant_text:
        assistant_text = "I processed your request."

    # ==========================================
    # Transaction 2: Persist Assistant Message
    # ==========================================
    async with db_manager.session() as db:
        from mj.persistence.service import PersistenceService

        service = PersistenceService(db)
        await service.append_message(
            conversation_id=conv_id,
            role="assistant",
            content=assistant_text,
        )

    # Record assistant turn in memory contexts
    context_manager.record_assistant_turn(session_id=session_id, assistant_text=assistant_text)
    working_context_manager.record_assistant_response(session_id=session_id, assistant_text=assistant_text)

    return ChatResponse(
        message=ChatMessageResponse(
            role="assistant",
            content=assistant_text,
        ),
        model=answering_model,
        finish_reason=finish_reason,
        truncated=is_truncated(finish_reason),
        memory=memory_outcome,
    )
