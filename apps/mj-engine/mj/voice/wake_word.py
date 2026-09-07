"""Local wake-word detection (Phase 6.8).

Runs openWakeWord's pretrained models through ONNX on the same 16 kHz mono PCM the
voice session already uses. Everything stays on the machine - always-on listening that
streamed audio to a cloud service would be a much bigger thing to ask of the user than
the push-to-talk voice mode already is.

Measured on this machine with Windows TTS audio: "hey jarvis" scores 0.998, while
"open notepad and set the volume to thirty" scores 0.000 and "hey there how are you
doing today" scores 0.001 - the margin the default threshold sits in.

The model is ~1.3MB and loads lazily, so importing this module costs nothing until
the user actually turns always-on listening on. Measured cost once listening: 1.76ms
of CPU per 80ms of audio, about 2.2% of one core - cheap enough to leave running,
which is what makes always-on viable at all.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from mj.core.logging import get_logger

logger = get_logger("mj.voice.wake_word")

FRAME_SAMPLES = 1280
"""Samples openWakeWord expects per prediction: 80ms at 16 kHz."""

DEFAULT_THRESHOLD = 0.5
"""Score above which a frame counts as the wake word. The measured gap between a real
utterance (0.998) and unrelated speech (0.001) is wide enough that the exact value here
is not delicate."""

REFRACTORY_SECONDS = 3.0
"""Quiet period after a detection. The phrase spans many frames, so without this one
"hey jarvis" would fire repeatedly as its own audio keeps scoring high."""

AVAILABLE_WAKE_WORDS = ("hey_jarvis", "hey_mycroft", "alexa", "hey_rhasspy")
"""Pretrained models shipped by openWakeWord. There is no pretrained "hey MJ" - making
one is a training project of its own - so "hey jarvis" is the default as the closest
fit for what MJ is."""


class WakeWordDetector:
    """Scores incoming PCM frames against one pretrained wake word."""

    def __init__(
        self,
        wake_word: str = "hey_jarvis",
        threshold: float = DEFAULT_THRESHOLD,
        model: Any | None = None,
    ) -> None:
        self.wake_word = wake_word
        self.threshold = threshold
        self._model = model
        self._buffer = np.empty(0, dtype=np.int16)
        self._last_detection_at: float | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            from openwakeword.model import Model

            self._model = Model(wakeword_models=[self.wake_word], inference_framework="onnx")
        return self._model

    def reset(self) -> None:
        """Forget buffered audio and any recent detection."""
        self._buffer = np.empty(0, dtype=np.int16)
        self._last_detection_at = None
        if self._model is not None:
            self._model.reset()

    def process(self, pcm_bytes: bytes, now: float | None = None) -> float | None:
        """Feed 16-bit mono PCM and return the score when the wake word fires.

        Returns None while nothing has been detected, including during the refractory
        period after a detection. Audio is buffered so callers can pass chunks of any
        size - the client's frames do not line up with the model's 80ms window.
        """
        if not pcm_bytes:
            return None

        self._buffer = np.concatenate([self._buffer, np.frombuffer(pcm_bytes, dtype=np.int16)])

        best: float | None = None
        while len(self._buffer) >= FRAME_SAMPLES:
            frame = self._buffer[:FRAME_SAMPLES]
            self._buffer = self._buffer[FRAME_SAMPLES:]
            try:
                scores = self._get_model().predict(frame)
            except Exception:
                logger.warning("Wake word inference failed", exc_info=True)
                return None
            score = float(scores.get(self.wake_word, 0.0))
            if score >= self.threshold and (best is None or score > best):
                best = score

        if best is None:
            return None

        current = now if now is not None else time.monotonic()
        if self._last_detection_at is not None and current - self._last_detection_at < REFRACTORY_SECONDS:
            return None

        self._last_detection_at = current
        return best
