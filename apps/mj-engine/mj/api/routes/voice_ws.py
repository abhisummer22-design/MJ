"""Real-time voice WebSocket - binary PCM16 audio in, PCM24 audio + JSON events out."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status

from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.security.auth import verify_ws_auth
from mj.voice.live_session import LiveVoiceSession

logger = get_logger("mj.voice.ws")

router = APIRouter(tags=["voice"])


@router.websocket("/ws/voice")
async def voice_websocket_endpoint(
    websocket: WebSocket,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """One Gemini Live voice conversation per connection.

    The client streams raw 16kHz mono PCM16 audio as binary frames continuously - a real
    microphone doesn't "pause" between utterances, it sends silence, so the client should
    do the same rather than stopping the stream. Silence between utterances is what lets
    Live's own VAD segment turns. Non-audio events (transcripts, tool status, errors,
    interruption) arrive as JSON text frames; audio replies arrive as binary frames.
    """
    settings = getattr(websocket.app.state, "settings", None) or settings

    if not verify_ws_auth(websocket):
        logger.warning("Rejected unauthenticated WebSocket connection on /ws/voice")
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Unauthorized: missing or invalid session authentication token",
        )
        return

    await websocket.accept()
    session_id = websocket.query_params.get("session_id", "default-voice-session")
    logger.info("Voice WebSocket client connected to /ws/voice (session_id=%s)", session_id)

    async def incoming_audio() -> AsyncIterator[bytes]:
        # A disconnect here just ends the generator normally (mic stream over) rather than
        # raising through it - LiveVoiceSession.run() treats "the audio source ended" as
        # the ordinary shutdown signal, not an error.
        try:
            while True:
                yield await websocket.receive_bytes()
        except WebSocketDisconnect:
            return

    voice_session = LiveVoiceSession(session_id=session_id, settings=settings)

    try:
        async for event in voice_session.run(incoming_audio()):
            if event.type == "audio":
                await websocket.send_bytes(event.data or b"")
            else:
                await websocket.send_json({"type": event.type, "text": event.text, "detail": event.detail})
    except WebSocketDisconnect:
        logger.info("Voice WebSocket client disconnected from /ws/voice (session_id=%s)", session_id)
    except Exception:
        logger.exception("Unhandled error on voice WebSocket connection (session_id=%s)", session_id)
