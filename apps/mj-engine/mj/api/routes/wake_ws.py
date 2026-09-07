"""Always-on wake word WebSocket (Phase 6.8).

The client streams the same 16 kHz mono PCM the voice session uses, and gets back a
single JSON event when the wake word is heard. Detection runs locally through
openWakeWord; no audio leaves the machine and none of it is stored.

Deliberately separate from /ws/voice: this connection is open for as long as always-on
listening is enabled, while a voice session is a conversation with a beginning and an
end. Keeping a Gemini Live connection open just to wait for a wake word would be both
expensive and a much larger privacy ask.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status

from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.core.session_logger import log_session_activity
from mj.preferences import load_preferences
from mj.security.auth import verify_ws_auth
from mj.voice.wake_word import AVAILABLE_WAKE_WORDS, WakeWordDetector

logger = get_logger("mj.voice.wake_ws")

router = APIRouter(tags=["voice"])


@router.websocket("/ws/wake")
async def wake_word_websocket_endpoint(
    websocket: WebSocket,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Listen for the wake word in streamed audio and report when it is heard."""
    settings = getattr(websocket.app.state, "settings", None) or settings

    if not verify_ws_auth(websocket):
        logger.warning("Rejected unauthenticated WebSocket connection on /ws/wake")
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Unauthorized: missing or invalid session authentication token",
        )
        return

    await websocket.accept()
    session_id = websocket.query_params.get("session_id", "default-wake-session")

    preferences = await load_preferences()
    if not preferences.wake_word_enabled:
        # The client should not have connected, but the engine is the authority on
        # whether always-on listening is allowed to run at all.
        await websocket.send_json({"type": "WAKE_DISABLED"})
        await websocket.close()
        return

    # .value, not the enum: str(WakeWord.ALEXA) is "WakeWord.ALEXA", which would be used
    # verbatim as the model name and find no model file.
    wake_word = preferences.wake_word.value
    if wake_word not in AVAILABLE_WAKE_WORDS:
        wake_word = "hey_jarvis"
    detector = WakeWordDetector(wake_word=wake_word)
    logger.info("Wake word listener connected (session_id=%s, word=%s)", session_id, wake_word)
    log_session_activity(session_id=session_id, event="WAKE_LISTENING_STARTED", details=f"word={wake_word}")

    try:
        while True:
            chunk = await websocket.receive_bytes()
            # Inference is short but synchronous; keeping it off the event loop stops it
            # from adding latency to everything else the engine is serving.
            score = await asyncio.to_thread(detector.process, chunk)
            if score is not None:
                log_session_activity(
                    session_id=session_id,
                    event="WAKE_WORD_DETECTED",
                    details=f"word={wake_word} score={score:.3f}",
                )
                await websocket.send_json({"type": "WAKE_DETECTED", "wake_word": wake_word, "score": score})
    except WebSocketDisconnect:
        logger.info("Wake word listener disconnected (session_id=%s)", session_id)
    except Exception:
        logger.exception("Wake word listener failed")
    finally:
        log_session_activity(session_id=session_id, event="WAKE_LISTENING_STOPPED", details=f"word={wake_word}")
