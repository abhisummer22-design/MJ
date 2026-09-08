"""Unit tests for local wake-word detection and its WebSocket (Phase 6.8).

The detector's buffering, thresholding and refractory logic are tested against a fake
model so they run fast and deterministically; that the real model actually recognises
the phrase was verified separately against synthesized speech (see wake_word.py).
"""

from collections.abc import Generator

import numpy as np
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.main import create_app
from mj.preferences import invalidate_cache
from mj.voice.wake_word import _CUSTOM_MODELS, AVAILABLE_WAKE_WORDS, FRAME_SAMPLES, REFRACTORY_SECONDS, WakeWordDetector


class _FakeModel:
    """Returns a queued score per predicted frame, then zeroes."""

    def __init__(self, scores: list[float]) -> None:
        self.scores = list(scores)
        self.frames_seen = 0

    def predict(self, frame: np.ndarray) -> dict[str, float]:
        self.frames_seen += 1
        score = self.scores.pop(0) if self.scores else 0.0
        return {"hey_jarvis": score}

    def reset(self) -> None:
        self.frames_seen = 0


def _pcm(frames: int) -> bytes:
    return np.zeros(FRAME_SAMPLES * frames, dtype=np.int16).tobytes()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    settings = Settings(
        APP_NAME="MJ-Wake-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)
    invalidate_cache()
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as c:
        yield c
    invalidate_cache()


# ==========================================
# Detector
# ==========================================


def test_quiet_audio_never_fires():
    detector = WakeWordDetector(model=_FakeModel([0.01, 0.02, 0.0]))

    assert detector.process(_pcm(3)) is None


def test_a_scoring_frame_fires():
    detector = WakeWordDetector(model=_FakeModel([0.0, 0.97]))

    assert detector.process(_pcm(2)) == pytest.approx(0.97)


def test_score_below_the_threshold_does_not_fire():
    detector = WakeWordDetector(threshold=0.9, model=_FakeModel([0.85]))

    assert detector.process(_pcm(1)) is None


def test_partial_chunks_are_buffered_until_a_full_frame_arrives():
    """Client audio chunks do not line up with the model's 80ms window."""
    model = _FakeModel([0.99])
    detector = WakeWordDetector(model=model)
    half = np.zeros(FRAME_SAMPLES // 2, dtype=np.int16).tobytes()

    assert detector.process(half) is None
    assert model.frames_seen == 0

    assert detector.process(half) == pytest.approx(0.99)
    assert model.frames_seen == 1


def test_refractory_period_stops_one_phrase_firing_repeatedly():
    """The phrase spans many frames, so several score high off a single utterance."""
    detector = WakeWordDetector(model=_FakeModel([0.99, 0.98, 0.97]))

    assert detector.process(_pcm(1), now=100.0) is not None
    assert detector.process(_pcm(1), now=100.5) is None
    assert detector.process(_pcm(1), now=100.0 + REFRACTORY_SECONDS + 0.1) is not None


def test_empty_audio_is_ignored():
    detector = WakeWordDetector(model=_FakeModel([0.99]))

    assert detector.process(b"") is None


def test_reset_clears_buffered_audio_and_recent_detection():
    model = _FakeModel([0.99, 0.99])
    detector = WakeWordDetector(model=model)
    detector.process(_pcm(1), now=100.0)

    detector.reset()

    assert detector.process(_pcm(1), now=100.5) is not None


def test_inference_failure_is_swallowed_rather_than_killing_the_listener():
    class _BrokenModel:
        def predict(self, frame: np.ndarray) -> dict[str, float]:
            raise RuntimeError("onnx exploded")

        def reset(self) -> None:
            pass

    detector = WakeWordDetector(model=_BrokenModel())

    assert detector.process(_pcm(1)) is None


def test_hey_mj_resolves_to_its_bundled_onnx_file(monkeypatch: pytest.MonkeyPatch):
    """"hey_mj" has no openWakeWord pretrained model to resolve by name - unlike
    "hey_jarvis" and friends, it has to be pointed at the .onnx file bundled with this
    project (see _CUSTOM_MODELS)."""
    captured: dict[str, list[str]] = {}

    class _StubModel:
        def __init__(self, wakeword_models: list[str], **kwargs: object) -> None:
            captured["wakeword_models"] = wakeword_models

    monkeypatch.setattr("openwakeword.model.Model", _StubModel)
    detector = WakeWordDetector(wake_word="hey_mj")

    detector._get_model()

    assert captured["wakeword_models"] == [str(_CUSTOM_MODELS["hey_mj"])]


def test_a_pretrained_wake_word_still_resolves_by_bare_name(monkeypatch: pytest.MonkeyPatch):
    """The custom-model resolution in _get_model must not change behaviour for the
    openWakeWord-provided models, which it looks up by name internally."""
    captured: dict[str, list[str]] = {}

    class _StubModel:
        def __init__(self, wakeword_models: list[str], **kwargs: object) -> None:
            captured["wakeword_models"] = wakeword_models

    monkeypatch.setattr("openwakeword.model.Model", _StubModel)
    detector = WakeWordDetector(wake_word="hey_jarvis")

    detector._get_model()

    assert captured["wakeword_models"] == ["hey_jarvis"]


def test_the_bundled_hey_mj_model_file_actually_exists():
    """A missing file here would only surface once a real detector tried to load it -
    fail fast instead."""
    assert _CUSTOM_MODELS["hey_mj"].is_file()


def test_hey_mj_is_offered_as_an_available_wake_word():
    assert "hey_mj" in AVAILABLE_WAKE_WORDS


# ==========================================
# WebSocket
# ==========================================


def test_wake_socket_refuses_when_listening_is_off(client: TestClient):
    """Default is off, and the engine - not the client - is the authority on that."""
    with client.websocket_connect("/ws/wake") as ws:
        assert ws.receive_json() == {"type": "WAKE_DISABLED"}


def test_wake_socket_requires_auth():
    settings = Settings(APP_NAME="MJ-Wake-Test", APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with (
        TestClient(app) as unauthenticated,
        pytest.raises(WebSocketDisconnect),
        unauthenticated.websocket_connect("/ws/wake"),
    ):
        pass


def test_wake_socket_reports_a_detection(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    client.put("/preferences", json={"wake_word_enabled": True})

    def fake_process(self: WakeWordDetector, pcm_bytes: bytes, now: float | None = None) -> float | None:
        return 0.98

    monkeypatch.setattr("mj.voice.wake_word.WakeWordDetector.process", fake_process)

    with client.websocket_connect("/ws/wake") as ws:
        ws.send_bytes(_pcm(1))
        event = ws.receive_json()

    assert event["type"] == "WAKE_DETECTED"
    assert event["wake_word"] == "hey_jarvis"
    assert event["score"] == pytest.approx(0.98)


def test_wake_socket_honours_the_chosen_wake_word(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    client.put("/preferences", json={"wake_word_enabled": True, "wake_word": "alexa"})

    captured: dict[str, str] = {}
    original_init = WakeWordDetector.__init__

    def spy_init(self: WakeWordDetector, *args: object, **kwargs: object) -> None:
        captured["wake_word"] = str(kwargs.get("wake_word"))
        original_init(self, *args, **kwargs)

    monkeypatch.setattr("mj.voice.wake_word.WakeWordDetector.__init__", spy_init)

    with client.websocket_connect("/ws/wake") as ws:
        ws.send_bytes(_pcm(1))

    assert captured["wake_word"] == "alexa"
