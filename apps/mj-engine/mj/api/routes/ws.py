"""Real-time WebSocket streaming route with persistence and NLP input normalization."""

import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.core.config import Settings, get_settings
from mj.core.errors import AIException, InvalidRequestException
from mj.core.logging import get_logger
from mj.nlp import get_nlp_service
from mj.persistence.database import get_db_manager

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
# WebSocket Endpoint Handler
# ==========================================


@router.websocket("/ws")
async def websocket_chat_endpoint(
    websocket: WebSocket,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Accept WebSocket connections, stream LLM responses in real-time, and persist conversation history."""
    await websocket.accept()
    logger.info("WebSocket client connected to /ws")

    provider: AIProvider = get_ai_provider(settings)
    db_manager = get_db_manager(settings)
    nlp_service = get_nlp_service()
    active_stream: bool = False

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

                if active_stream:
                    await websocket.send_json(
                        WSErrorMessage(
                            request_id=user_input.request_id,
                            error=WSErrorDetail(
                                code="STREAM_BUSY",
                                message="A stream is already active for this session. Wait for completion.",
                            ),
                        ).model_dump()
                    )
                    continue

                active_stream = True
                req_id = user_input.request_id
                session_id = user_input.session_id or "default-session"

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
                    active_stream = False
                    continue

                conv_id: str | None = None
                raw_history = []

                # ==========================================
                # Transaction 1: Persist User Message & Fetch History
                # ==========================================
                try:
                    async with db_manager.session() as db:
                        from mj.persistence.service import PersistenceService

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
                        raw_history = await service.get_conversation_history(conversation_id=conv_id, limit=10)
                except Exception:
                    logger.exception("Failed to persist user message in Transaction 1")

                try:
                    # 1. Send RESPONSE_START
                    await websocket.send_json(WSResponseStartMessage(request_id=req_id).model_dump())

                    messages_payload = [ChatMessagePayload(role=m.role, content=m.content) for m in raw_history]
                    if not messages_payload:
                        messages_payload = [ChatMessagePayload(role="user", content=user_text)]

                    ai_req = AIRequest(
                        model=settings.AI_MODEL or "qwen3:14b",
                        messages=messages_payload,
                        temperature=0.7,
                        stream=True,
                    )

                    accumulated_chunks: list[str] = []

                    # 2. Stream chunks incrementally
                    async for chunk in provider.stream(ai_req):
                        if chunk:
                            accumulated_chunks.append(chunk)
                            await websocket.send_json(WSTextDeltaMessage(request_id=req_id, content=chunk).model_dump())

                    # 3. Send RESPONSE_COMPLETE
                    await websocket.send_json(WSResponseCompleteMessage(request_id=req_id).model_dump())

                    # ==========================================
                    # Transaction 2: Persist Accumulated Assistant Message
                    # ==========================================
                    completed_content = "".join(accumulated_chunks).strip()
                    if completed_content and conv_id:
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
                finally:
                    active_stream = False

            elif msg_type == "INTERRUPT":
                logger.info("Received INTERRUPT for request_id: %s", raw_data.get("request_id"))
                active_stream = False

            else:
                await websocket.send_json(
                    WSErrorMessage(
                        request_id=raw_data.get("request_id", "unknown"),
                        error=WSErrorDetail(
                            code="UNKNOWN_MESSAGE_TYPE",
                            message=f"Unsupported message type '{msg_type}'.",
                        ),
                    ).model_dump()
                )

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected from /ws")
    except Exception:
        logger.exception("Unhandled error on WebSocket connection")
