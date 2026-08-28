"""Real-time WebSocket streaming route for MJ Assistant."""

import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from mj.ai import get_ai_provider
from mj.ai.base import AIProvider, AIRequest, ChatMessagePayload
from mj.core.config import Settings, get_settings
from mj.core.errors import AIException
from mj.core.logging import get_logger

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
    """Accept WebSocket connections and stream LLM responses in real-time."""
    await websocket.accept()
    logger.info("WebSocket client connected to /ws")

    provider: AIProvider = get_ai_provider(settings)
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

                try:
                    # 1. Send RESPONSE_START
                    await websocket.send_json(
                        WSResponseStartMessage(request_id=req_id).model_dump()
                    )

                    ai_req = AIRequest(
                        model=settings.AI_MODEL or "qwen3:14b",
                        messages=[ChatMessagePayload(role="user", content=user_input.text.strip())],
                        temperature=0.7,
                        stream=True,
                    )

                    # 2. Stream chunks incrementally
                    async for chunk in provider.stream(ai_req):
                        if chunk:
                            await websocket.send_json(
                                WSTextDeltaMessage(request_id=req_id, content=chunk).model_dump()
                            )

                    # 3. Send RESPONSE_COMPLETE
                    await websocket.send_json(
                        WSResponseCompleteMessage(request_id=req_id).model_dump()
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
                finally:
                    active_stream = False

            elif msg_type == "INTERRUPT":
                logger.info("Received INTERRUPT for request_id: %s", raw_data.get("request_id"))
                # Cancellation logic placeholder for Phase 5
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
