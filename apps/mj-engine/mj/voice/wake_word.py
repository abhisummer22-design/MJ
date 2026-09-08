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

"hey_mj" is a custom model, trained (not pretrained) specifically for this project using
openWakeWord's own training pipeline (8,000 synthetic TTS positive/adversarial examples,
augmented with real reverb and ~2,000 hours of precomputed negative-audio features,
trained for 50,000 steps on a local GPU via WSL2 - Windows is not a supported platform
for the training tooling itself, only for running the resulting model). The training
run's own held-out set: 0.904 accuracy, 0.813 recall, 0.177 false positives/hour. A
separate manual check against 10 fresh TTS voices not used in training scored every
genuine "hey mj" utterance at 0.54-0.98 (all correctly above the 0.5 threshold) and 9
unrelated phrases (including "hey jarvis", "hey siri", "okay google" and "majesty") at
0.0005-0.0007; the one exception, "hey MJ please", correctly scored 0.96 since it
actually contains the phrase. Real, reliable detection - a smaller first attempt at
1,000 samples/10,000 steps only caught 1 of 3 fresh utterances, which is why this one is
sized the way it is.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np

from mj.core.logging import get_logger

logger = get_logger("mj.voice.wake_word")

FRAME_SAMPLES = 1280
"""Samples openWakeWord expects per prediction: 80ms at 16 kHz."""

DEFAULT_THRESHOLD = 0.5
"""Score above which a frame counts as the wake word. The measured gap between a real
utterance and unrelated speech is wide enough - for both the pretrained models and
"hey_mj" (see its own docstring note above) - that the exact value here is not delicate."""

REFRACTORY_SECONDS = 3.0
"""Quiet period after a detection. The phrase spans many frames, so without this one
"hey jarvis" would fire repeatedly as its own audio keeps scoring high."""

_CUSTOM_MODELS_DIR = Path(__file__).parent / "models"
_CUSTOM_MODELS = {"hey_mj": _CUSTOM_MODELS_DIR / "hey_mj.onnx"}
"""Wake words with no openWakeWord pretrained model, trained for this project instead.
Bundled as a file next to this module rather than resolved by name like the pretrained
ones below, since openWakeWord has never heard of "hey mj"."""

AVAILABLE_WAKE_WORDS = ("hey_jarvis", "hey_mycroft", "alexa", "hey_rhasspy", "hey_mj")
"""Everything MJ can listen for: openWakeWord's pretrained models, plus "hey_mj" (see
_CUSTOM_MODELS above and its docstring note for how it was trained and measured).
"hey jarvis" stays the default, as the option that ships with MJ rather than one this
project trained itself."""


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

            # Pretrained words resolve by bare name inside openWakeWord itself; a custom
            # one (see _CUSTOM_MODELS) has to be pointed at its bundled .onnx file directly.
            model_ref = str(_CUSTOM_MODELS[self.wake_word]) if self.wake_word in _CUSTOM_MODELS else self.wake_word
            self._model = Model(wakeword_models=[model_ref], inference_framework="onnx")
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
