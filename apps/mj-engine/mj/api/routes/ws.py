"""Real-time WebSocket streaming route with persistence and NLP input normalization."""

import asyncio
import contextlib
import json
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field, ValidationError

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.ai.prompt import build_chat_messages
from mj.ai.response_guard import StreamTextFilter, is_truncated, sanitize_ai_text
from mj.context import get_context_manager
from mj.core.config import Settings, get_settings
from mj.core.errors import AIException, InvalidRequestException
from mj.core.logging import get_logger
from mj.core.session_logger import log_session_activity
from mj.documents.prompt import attach_passages
from mj.documents.turn import run_turn_documents
from mj.entities import get_entity_service
from mj.memory import MemorySaveOutcome, run_turn_memory
from mj.nlp import get_nlp_service
from mj.nlp.command_matcher import is_clear_chat_command
from mj.persistence.database import get_db_manager
from mj.preferences.models import UserPreferences

from mj.security.auth import verify_ws_auth
from mj.working_context import get_working_context_manager

logger = get_logger("mj.ws")

router = APIRouter(tags=["websocket"])


# ==========================================
# Client -> Server Message Schemas
# ==========================================


class WSUserInputMessage(BaseModel):
    """User input prompt sent over WebSocket."""

    type: Literal["USER_INPUT"]
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    session_id: str = Field(default="default-session")
    input_type: str = Field(default="text")
    text: str = Field(..., min_length=1)


class WSInterruptMessage(BaseModel):
    """Cancellation / Interrupt signal sent over WebSocket."""

    type: Literal["INTERRUPT"]
    request_id: str


# ==========================================
# Server -> Client Message Schemas
# ==========================================


class WSResponseStartMessage(BaseModel):
    """Signal indicating AI generation has started."""

    type: Literal["RESPONSE_START"] = "RESPONSE_START"
    request_id: str


class WSTextDeltaMessage(BaseModel):
    """Incremental token/chunk delta from the model."""

    type: Literal["TEXT_DELTA"] = "TEXT_DELTA"
    request_id: str
    content: str


class WSResponseCompleteMessage(BaseModel):
    """Signal indicating AI generation has completed successfully."""

    type: Literal["RESPONSE_COMPLETE"] = "RESPONSE_COMPLETE"
    request_id: str
    truncated: bool = Field(
        default=False,
        description="True when the provider stopped generation at the token budget",
    )
    memory: MemorySaveOutcome | None = Field(
        default=None,
        description=(
            "What became of the memory this turn tried to keep. Optional, like `truncated`: a turn that "
            "never reached memory work (an interrupt, a cleared chat) leaves it unset. `error` is set "
            "only when the memory store itself failed."
        ),
    )


class WSErrorDetail(BaseModel):
    """Structured error payload in WebSocket error events."""

    code: str
    message: str


class WSErrorMessage(BaseModel):
    """Error event sent over WebSocket."""

    type: Literal["ERROR"] = "ERROR"
    request_id: str
    error: WSErrorDetail


# ==========================================
# Model-driven turns
# ==========================================


async def _stream_llm_turn(
    websocket: WebSocket,
    turn: Any,
    *,
    request_id: str,
    session_id: str,
    conversation_id: str | None,
    db_manager: Any,
    interrupt_event: asyncio.Event,
    context_manager: Any,
    working_context_manager: Any,
    memory: MemorySaveOutcome | None = None,
) -> None:
    """Stream one `LLMTurn` to the client, then persist what was said.

    The turn yields the reply as the model writes it, and when the model asks for PC actions it runs them
    and yields the outcome, so from here a chat answer and an action look the same: text deltas, then done.
    RESPONSE_START goes out with the first text rather than up front, so the UI keeps showing "working"
    while an action runs instead of an empty message bubble.

    `memory` is the turn's memory-save outcome, already settled by the caller before generation began.
    It rides on the completion message so every route through this handler reports it, not just the
    keyword-routed one.
    """
    accumulated: list[str] = []
    stream_filter = StreamTextFilter()
    started = False
    interrupted = False

    async def start_once() -> None:
        nonlocal started
        if not started:
            started = True
            await websocket.send_json(WSResponseStartMessage(request_id=request_id).model_dump())

    async def send_text(text: str) -> None:
        await start_once()
        accumulated.append(text)
        await websocket.send_json(WSTextDeltaMessage(request_id=request_id, content=text).model_dump())

    pieces = turn.pieces()
    try:
        async for chunk in pieces:
            if interrupt_event.is_set():
                interrupted = True
                break
            safe_chunk = stream_filter.feed(chunk)
            if not accumulated:
                safe_chunk = safe_chunk.lstrip()
            if safe_chunk:
                await send_text(safe_chunk)
    finally:
        # Closing the generator (not just the turn) is what runs its cleanup when the user stops mid-way.
        await pieces.aclose()
        await turn.aclose()

    trailing = stream_filter.flush()
    if trailing and not interrupted:
        await send_text(trailing)

    completed_content = sanitize_ai_text("".join(accumulated))
    if not completed_content:
        if interrupted:
            await start_once()
            await websocket.send_json(WSResponseCompleteMessage(request_id=request_id).model_dump())
            return
        await websocket.send_json(
            WSErrorMessage(
                request_id=request_id,
                error=WSErrorDetail(
                    code="EMPTY_RESPONSE",
                    message="The AI provider returned no usable content for this request.",
                ),
            ).model_dump()
        )
        return

    if conversation_id:
        try:
            async with db_manager.session() as db:
                from mj.persistence.service import PersistenceService

                service = PersistenceService(db)
                await service.append_message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=completed_content,
                    id=f"asst-{request_id}",
                    # Kept so later turns are told what was done, without being shown this reply to imitate.
                    metadata_json={"actions": list(turn.actions)} if turn.actions else None,
                )
        except Exception:
            logger.exception("Failed to persist assistant message in Transaction 2")

        context_manager.record_assistant_turn(session_id=session_id, assistant_text=completed_content)
        working_context_manager.record_assistant_response(session_id=session_id, assistant_text=completed_content)

    await websocket.send_json(
        WSResponseCompleteMessage(
            request_id=request_id,
            truncated=is_truncated(turn.finish_reason) and not interrupted,
            memory=memory,
        ).model_dump()
    )


# ==========================================
# WebSocket Endpoint Handler
# ==========================================


@router.websocket("/ws")
async def websocket_chat_endpoint(
    websocket: WebSocket,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Accept WebSocket connections, stream LLM responses in real-time, and persist conversation history."""
    # Prefer the settings this app instance was created with, matching /chat.
    settings = getattr(websocket.app.state, "settings", None) or settings

    # Enforce WebSocket authentication
    if not verify_ws_auth(websocket):
        logger.warning("Rejected unauthenticated WebSocket connection on /ws")
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Unauthorized: missing or invalid session authentication token",
        )
        return

    await websocket.accept()
    logger.info("WebSocket client connected to /ws (authenticated)")

    db_manager = get_db_manager(settings)
    nlp_service = get_nlp_service()

    interrupt_event = asyncio.Event()

    from mj.confirmation.events import register_confirmation_listener, unregister_confirmation_listener
    from mj.execution.events import register_execution_listener, unregister_execution_listener

    async def ws_event_forwarder(event_dict: dict[str, Any]) -> None:
        try:
            await websocket.send_json(event_dict)
        except Exception:
            pass

    register_execution_listener(ws_event_forwarder)
    register_confirmation_listener(ws_event_forwarder)

    incoming: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def frame_reader() -> None:
        """Own the socket read so an INTERRUPT is seen the moment it arrives.

        Handling a request takes seconds - tool execution, then token streaming. If the
        same loop also owned the read, an interrupt would sit unread until the very work
        it was meant to stop had already finished. Interrupts are acted on here directly;
        everything else is queued for the processing loop below.
        """
        try:
            while True:
                raw_text = await websocket.receive_text()
                try:
                    raw_data = json.loads(raw_text)
                except json.JSONDecodeError:
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id="unknown",
                            error=WSErrorDetail(
                                code="INVALID_JSON",
                                message="Invalid JSON payload sent to WebSocket.",
                            ),
                        ).model_dump()
                    )
                    continue

                if raw_data.get("type") == "INTERRUPT":
                    interrupt_event.set()
                    log_session_activity(
                        session_id="default-session",
                        event="WS_INTERRUPT",
                        details=f"req_id={raw_data.get('request_id', 'unknown')}",
                    )
                    continue

                await incoming.put(raw_data)
        except WebSocketDisconnect:
            logger.info("WebSocket client disconnected from /ws")
        finally:
            await incoming.put(None)  # release the processing loop

    reader_task: asyncio.Task[None] = asyncio.create_task(frame_reader())

    try:
        while True:
            raw_data = await incoming.get()
            if raw_data is None:
                break

            msg_type = raw_data.get("type")

            if msg_type == "USER_INPUT":
                try:
                    user_input = WSUserInputMessage.model_validate(raw_data)
                except ValidationError as val_err:
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id=raw_data.get("request_id", "unknown"),
                            error=WSErrorDetail(
                                code="VALIDATION_ERROR",
                                message=str(val_err),
                            ),
                        ).model_dump()
                    )
                    continue

                # A stop pressed after the previous answer finished must not kill this one.
                interrupt_event.clear()
                req_id = user_input.request_id
                session_id = user_input.session_id or "default-session"

                # Built for each message, not once per connection: a key or provider order changed on the
                # Settings screen is applied to the live settings, and a connection can outlive that.
                provider: AIProvider = get_ai_provider(settings)

                log_session_activity(
                    session_id=session_id,
                    event="WS_MESSAGE_RECEIVED",
                    details=f"req_id={req_id} input_type={user_input.input_type}",
                )

                # 1. NLP Normalization
                try:
                    normalized = nlp_service.normalize(
                        raw_text=user_input.text,
                        request_id=req_id,
                        session_id=session_id,
                    )
                    user_text = normalized.normalized_text
                except (InvalidRequestException, ValidationError, ValueError) as norm_err:
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id=req_id,
                            error=WSErrorDetail(
                                code="INVALID_INPUT",
                                message=str(norm_err),
                            ),
                        ).model_dump()
                    )
                    continue

                # 2. Context & Reference Tracking (Step 1.3)
                context_manager = get_context_manager()
                conv_context, references = context_manager.record_user_turn(
                    session_id=session_id,
                    normalized_input=normalized,
                )

                # 3. Entity Extraction & Resolution (Step 1.4)
                entity_service = get_entity_service()
                resolved_request = entity_service.resolve_request(
                    normalized_input=normalized,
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
                    try:
                        async with db_manager.session() as db:
                            from mj.persistence.service import PersistenceService

                            service = PersistenceService(db)
                            await service.clear_session_messages(session_id=session_id)
                    except Exception:
                        logger.exception("Failed to clear messages from database for session %s", session_id)

                    context_manager = get_context_manager()
                    context_manager.clear_context(session_id)
                    working_context_manager = get_working_context_manager()
                    working_context_manager.clear(session_id)

                    await websocket.send_json(WSResponseStartMessage(request_id=req_id).model_dump())
                    await websocket.send_json(
                        WSTextDeltaMessage(request_id=req_id, content="Chat history cleared.").model_dump()
                    )
                    await websocket.send_json(
                        WSResponseCompleteMessage(request_id=req_id, truncated=False).model_dump()
                    )
                    continue

                conv_id: str | None = None
                raw_history = []
                memory_context: list[dict] = []
                memory_outcome: MemorySaveOutcome | None = None
                # Defaults stand if the transaction below fails, so a database problem
                # degrades MJ to its shipped behaviour rather than breaking the reply.
                preferences = UserPreferences()
                previous_text: str | None = None

                # ==========================================
                # Transaction 1: Persist User Message & Fetch History
                # ==========================================

                try:
                    async with db_manager.session() as db:
                        from mj.memory.extractor import previous_user_message
                        from mj.persistence.service import PersistenceService
                        from mj.preferences import load_preferences

                        preferences = await load_preferences(db)

                        service = PersistenceService(db)
                        conv = await service.resolve_active_conversation(session_id=session_id)
                        conv_id = conv.id

                        await service.append_message(
                            conversation_id=conv_id,
                            role="user",
                            content=user_text,
                            id=f"usr-{req_id}",
                            metadata_json={
                                "raw_text": normalized.raw_text,
                                "language": normalized.language.value,
                                "is_question": normalized.is_question,
                                "is_command": normalized.is_command,
                            },
                        )
                        raw_history = await service.get_recent_conversation_history(
                            conversation_id=conv_id,
                            limit=settings.AI_HISTORY_LIMIT,
                        )
                        # A "remember this" with nothing else in it means what the user said just before it.
                        previous_text = previous_user_message(raw_history)
                except Exception:
                    logger.exception("Failed to persist user message in Transaction 1")

                # ==========================================
                # Transaction 1b: Long-Term Memory
                # ==========================================
                #
                # Its own transaction, deliberately. The save used to run inside the transaction above
                # under one `except Exception`, so anything it raised rolled the user's own message back
                # with it: the turn was answered and persisted, with no trace of the question that caused
                # it. A memory store that is unavailable now costs the reply its memory context and
                # nothing else, and says so instead of failing quietly.

                async with db_manager.session() as memory_db:
                    memory_outcome, memory_context = await run_turn_memory(
                        text=user_text,
                        previous_text=previous_text,
                        capture_enabled=preferences.memory_capture_enabled,
                        db=memory_db,
                    )

                # Its own transaction and the same reasoning as the memory block above: a document
                # index that is unavailable costs the reply its reference passages, never the turn. It
                # reads nothing from the conversation and deletes nothing, so `clear chat` - handled
                # earlier in this loop, before any of this runs - cannot reach it.
                async with db_manager.session() as document_db:
                    document_outcome, document_context = await run_turn_documents(
                        text=user_text,
                        db=document_db,
                        settings=settings,
                    )

                if document_outcome.failed:
                    logger.error(
                        "Document retrieval failed for turn %s; answering without it: status=%s error=%s",
                        req_id,
                        document_outcome.status,
                        document_outcome.error,
                    )

                if memory_outcome.failed:
                    logger.error(
                        "Long-term memory failed for turn %s; answering without it: status=%s error=%s",
                        req_id,
                        memory_outcome.status,
                        memory_outcome.error,
                    )
                log_session_activity(
                    session_id=session_id,
                    event="MEMORY_CAPTURE",
                    details=(
                        f"status={memory_outcome.status} memory_id={memory_outcome.memory_id} "
                        f"failed={memory_outcome.failed}"
                    ),
                )

                # ==========================================
                # AgentController Routing & Execution Pipeline
                # ==========================================
                from mj.agent.controller import get_default_agent_controller
                from mj.agent.llm_turn import ChatContext, history_for_model
                from mj.agent.models import AgentStatus

                agent_controller = get_default_agent_controller()

                # The AI model gets first go at deciding what a message asks for, exactly as it does by
                # voice. If it is off, cannot be reached, or cannot call functions, this is None and the
                # keyword router below handles the message as it always did.
                llm_turn = None
                model_history, recent_actions = history_for_model(raw_history)
                try:
                    llm_turn = await agent_controller.open_llm_turn(
                        user_text,
                        session_id=session_id,
                        request_id=req_id,
                        conversation_id=conv_id,
                        chat=ChatContext(
                            history=model_history,
                            memory_context=memory_context,
                            preferences=preferences,
                            recent_actions=recent_actions,
                            document_context=document_context,
                        ),
                        settings=settings,
                    )
                except Exception:
                    logger.exception("Could not start a model-driven turn; using keyword routing")

                if llm_turn is not None:
                    try:
                        await _stream_llm_turn(
                            websocket,
                            llm_turn,
                            request_id=req_id,
                            session_id=session_id,
                            conversation_id=conv_id,
                            db_manager=db_manager,
                            interrupt_event=interrupt_event,
                            context_manager=context_manager,
                            working_context_manager=working_context_manager,
                            memory=memory_outcome,
                        )
                    except AIException as ai_err:
                        logger.warning("AI error during model-driven turn: %s", ai_err.message)
                        await websocket.send_json(
                            WSErrorMessage(
                                request_id=req_id,
                                error=WSErrorDetail(code=ai_err.code, message=ai_err.message),
                            ).model_dump()
                        )
                    except Exception:
                        logger.exception("Unexpected error during model-driven turn")
                        await websocket.send_json(
                            WSErrorMessage(
                                request_id=req_id,
                                error=WSErrorDetail(
                                    code="INTERNAL_SERVER_ERROR",
                                    message="An unexpected error occurred during generation.",
                                ),
                            ).model_dump()
                        )
                    continue

                agent_result = await agent_controller.handle_user_request(
                    user_input=user_text,
                    session_id=session_id,
                    request_id=req_id,
                    conversation_id=conv_id,
                    normalized_input=normalized,
                    resolved_request=resolved_request,
                    conversation_context=conv_context,
                    working_context=working_context_manager.get(session_id),
                )

                if interrupt_event.is_set():
                    # Interrupted while the agent was still working. Whatever tool was
                    # mid-execution was allowed to finish - stopping a half-written file
                    # is worse than a wasted step - but MJ stays silent rather than
                    # answering something the user already moved on from.
                    await websocket.send_json(
                        WSResponseCompleteMessage(request_id=req_id, memory=memory_outcome).model_dump()
                    )
                    continue

                accumulated_chunks: list[str] = []
                stream_filter = StreamTextFilter()

                try:
                    # 1. Send RESPONSE_START
                    await websocket.send_json(WSResponseStartMessage(request_id=req_id).model_dump())

                    if agent_result.status == AgentStatus.COMPLETED and not agent_result.task_id:
                        # Direct conversational/greeting question: stream LLM response
                        history_payload = [ChatMessagePayload(role=m.role, content=m.content) for m in raw_history]
                        messages_payload = build_chat_messages(
                            history_payload,
                            fallback_user_text=user_text,
                            memory_context=memory_context,
                            preferences=preferences,
                            document_context=document_context,
                        )
                        messages_payload = attach_passages(messages_payload, document_context)

                        ai_req = AIRequest(
                            model=settings.AI_MODEL or "qwen3:14b",
                            messages=messages_payload,
                            temperature=0.7,
                            max_tokens=settings.AI_MAX_TOKENS,
                            stream=True,
                        )

                        # Stream chunks incrementally, stopping the moment the user interrupts.
                        interrupted = False
                        async for chunk in provider.stream(ai_req):
                            if interrupt_event.is_set():
                                interrupted = True
                                break
                            safe_chunk = stream_filter.feed(chunk)
                            if not accumulated_chunks:
                                safe_chunk = safe_chunk.lstrip()
                            if safe_chunk:
                                accumulated_chunks.append(safe_chunk)
                                await websocket.send_json(
                                    WSTextDeltaMessage(request_id=req_id, content=safe_chunk).model_dump()
                                )

                        trailing = stream_filter.flush()
                        if trailing:
                            accumulated_chunks.append(trailing)
                            await websocket.send_json(
                                WSTextDeltaMessage(request_id=req_id, content=trailing).model_dump()
                            )

                        completed_content = sanitize_ai_text("".join(accumulated_chunks))
                        if not completed_content:
                            if interrupted:
                                # Stopped before the first token - nothing said, nothing wrong.
                                await websocket.send_json(WSResponseCompleteMessage(request_id=req_id).model_dump())
                                continue
                            await websocket.send_json(
                                WSErrorMessage(
                                    request_id=req_id,
                                    error=WSErrorDetail(
                                        code="EMPTY_RESPONSE",
                                        message="The AI provider returned no usable content for this request.",
                                    ),
                                ).model_dump()
                            )
                            continue

                        # ==========================================
                        # Transaction 2: Persist Accumulated Assistant Message
                        # ==========================================
                        if conv_id:
                            try:
                                async with db_manager.session() as db:
                                    from mj.persistence.service import PersistenceService

                                    service = PersistenceService(db)
                                    await service.append_message(
                                        conversation_id=conv_id,
                                        role="assistant",
                                        content=completed_content,
                                        id=f"asst-{req_id}",
                                    )
                            except Exception:
                                logger.exception("Failed to persist assistant message in Transaction 2")

                            context_manager.record_assistant_turn(
                                session_id=session_id, assistant_text=completed_content
                            )
                            working_context_manager.record_assistant_response(
                                session_id=session_id, assistant_text=completed_content
                            )

                        await websocket.send_json(
                            WSResponseCompleteMessage(
                                request_id=req_id,
                                truncated=is_truncated(getattr(provider, "last_stream_finish_reason", None)),
                                memory=memory_outcome,
                            ).model_dump()
                        )

                    else:
                        # Action execution / Confirmation / Clarification result
                        if agent_result.status == AgentStatus.WAITING_CONFIRMATION:
                            completed_content = f"Action requires your confirmation: {agent_result.summary}"
                        elif agent_result.status in (AgentStatus.ABORTED, AgentStatus.FAILED):
                            completed_content = f"Action stopped: {agent_result.summary}"
                        else:
                            completed_content = agent_result.summary

                        if not completed_content:
                            completed_content = "I processed your request."

                        await websocket.send_json(
                            WSTextDeltaMessage(request_id=req_id, content=completed_content).model_dump()
                        )

                        # ==========================================
                        # Transaction 2: Persist Action Result Message
                        # ==========================================
                        if conv_id:
                            try:
                                async with db_manager.session() as db:
                                    from mj.persistence.service import PersistenceService

                                    service = PersistenceService(db)
                                    await service.append_message(
                                        conversation_id=conv_id,
                                        role="assistant",
                                        content=completed_content,
                                        id=f"asst-{req_id}",
                                    )
                            except Exception:
                                logger.exception("Failed to persist assistant message in Transaction 2")

                            context_manager.record_assistant_turn(
                                session_id=session_id, assistant_text=completed_content
                            )
                            working_context_manager.record_assistant_response(
                                session_id=session_id, assistant_text=completed_content
                            )

                        await websocket.send_json(
                            WSResponseCompleteMessage(
                                request_id=req_id,
                                truncated=False,
                                memory=memory_outcome,
                            ).model_dump()
                        )

                except AIException as ai_err:
                    logger.warning("AI error during stream: %s", ai_err.message)
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id=req_id,
                            error=WSErrorDetail(
                                code=ai_err.code,
                                message=ai_err.message,
                            ),
                        ).model_dump()
                    )
                except Exception:
                    logger.exception("Unexpected error during WebSocket streaming")
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id=req_id,
                            error=WSErrorDetail(
                                code="INTERNAL_SERVER_ERROR",
                                message="An unexpected error occurred during generation.",
                            ),
                        ).model_dump()
                    )
            else:
                await websocket.send_json(
                    WSErrorMessage(
                        request_id=raw_data.get("request_id", "unknown"),
                        error=WSErrorDetail(
                            code="UNKNOWN_MESSAGE_TYPE",
                            message=f"Message type '{msg_type}' is not supported.",
                        ),
                    ).model_dump()
                )

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected from /ws")
    except Exception:
        logger.exception("Unhandled error on WebSocket connection")
    finally:
        reader_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader_task
        unregister_execution_listener(ws_event_forwarder)
        unregister_confirmation_listener(ws_event_forwarder)
