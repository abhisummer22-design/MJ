"""Unit tests for releasing the idle embedding model (Phase 6.10).

Measured on this machine: the loaded model holds ~585MB and releasing it returns ~483MB
immediately, with a 0.72s reload. These tests cover the release policy; the memory
numbers themselves were verified by running it, not by asserting on RSS here - process
memory is far too noisy to assert on in a test suite.
"""

from typing import Any

from mj.memory.embeddings import IDLE_RELEASE_SECONDS, EmbeddingService


class _FakeModel:
    def embed(self, texts: list[str]) -> Any:
        import numpy as np

        return iter([np.array([0.1, 0.2, 0.3])])


def _loaded_service() -> EmbeddingService:
    service = EmbeddingService()
    service._model = _FakeModel()
    return service


def test_release_drops_a_loaded_model():
    service = _loaded_service()

    assert service.release() is True
    assert service._model is None


def test_release_is_a_no_op_when_nothing_is_loaded():
    assert EmbeddingService().release() is False


def test_idle_release_waits_for_the_timeout():
    service = _loaded_service()
    service.embed("something")
    used_at = service._last_used_at

    assert service.release_if_idle(idle_seconds=600, now=used_at + 599) is False
    assert service._model is not None


def test_idle_release_fires_once_the_timeout_passes():
    service = _loaded_service()
    service.embed("something")
    used_at = service._last_used_at

    assert service.release_if_idle(idle_seconds=600, now=used_at + 601) is True
    assert service._model is None


def test_a_model_that_was_never_used_is_left_alone():
    """No usage timestamp means nothing has run yet - releasing here would just undo
    the startup warmup before the first message ever arrives."""
    service = _loaded_service()

    assert service.release_if_idle(idle_seconds=1, now=10_000) is False


def test_embedding_records_when_it_was_last_used():
    service = _loaded_service()
    assert service._last_used_at is None

    service.embed("hello")

    assert service._last_used_at is not None


def test_the_model_reloads_after_a_release():
    """Releasing must not break the service - the next call loads it again."""
    service = EmbeddingService()
    loads = 0

    def fake_get_model() -> Any:
        nonlocal loads
        loads += 1
        service._model = _FakeModel()
        return service._model

    service._get_model = fake_get_model  # type: ignore[method-assign]

    assert service.embed("first") is not None
    service.release()
    assert service.embed("second") is not None
    assert loads == 2


def test_default_idle_window_is_long_enough_for_a_conversation():
    assert IDLE_RELEASE_SECONDS >= 300
