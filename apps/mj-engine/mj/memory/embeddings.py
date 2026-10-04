"""Local, offline text-embedding service for semantic long-term memory retrieval.

Uses a small multilingual ONNX model (~225MB, downloaded once and cached under
data/models/) so personal memory content - facts and preferences about the user -
never has to leave the machine to be compared for similarity. This mirrors MJ's
local-first design for the primary AI provider: cloud is a fallback, not the default,
for anything touching the user's own data.
"""

from __future__ import annotations

import gc
import math
import time
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from mj.core.logging import get_logger

if TYPE_CHECKING:
    from fastembed import TextEmbedding

logger = get_logger("mj.memory.embeddings")

EMBEDDING_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
"""Multilingual (Hindi/Hinglish/English) sentence embedding model, 384 dimensions.
Verified live: cosine similarity of 0.88 between an English and a Hinglish paraphrase
of the same fact, versus 0.05 for an unrelated fact - a wide enough margin to rank
paraphrased memories correctly regardless of which language the user used."""

EMBEDDING_CACHE_DIR = Path("data/models/fastembed")

IDLE_RELEASE_SECONDS = 600.0
"""How long the model may sit unused before it is dropped.

Measured: the loaded model holds ~585MB, and releasing it returns ~483MB immediately.
Reloading costs 0.72s. An assistant left open all day should not hold half a gigabyte
for a feature nobody is using, and ten minutes is long enough that no real conversation
ever pays that reload.
"""


class EmbeddingService:
    """Wraps a local ONNX embedding model, loaded lazily and released when idle."""

    def __init__(self, model_name: str = EMBEDDING_MODEL_NAME) -> None:
        self._model_name = model_name
        self._model: TextEmbedding | None = None
        self._last_used_at: float | None = None

    def _get_model(self) -> TextEmbedding:
        if self._model is None:
            from fastembed import TextEmbedding

            EMBEDDING_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._model = TextEmbedding(model_name=self._model_name, cache_dir=str(EMBEDDING_CACHE_DIR))
        return self._model

    def embed(self, text: str) -> list[float] | None:
        """Return an embedding vector for text, or None if the model is unavailable.

        Loading the model can fail (first run with no network, disk full) - callers
        must degrade gracefully to lexical-only ranking rather than crash on this.
        """
        if not text or not text.strip():
            return None
        try:
            model = self._get_model()
            self._last_used_at = time.monotonic()
            vector = next(model.embed([text.strip()]))
            return vector.tolist()
        except Exception:
            logger.warning("Embedding generation failed; falling back to lexical-only ranking", exc_info=True)
            return None

    def embed_many(self, texts: Sequence[str]) -> list[list[float] | None]:
        """Embed a batch, returning one vector per input in order (None where one could not be made).

        Same model, same lazy load and same idle bookkeeping as `embed` - this is a batching wrapper,
        not a second embedding model. It exists because indexing a folder calls this once per passage,
        and `embed()`'s one-text-per-call form pays the ONNX invocation overhead on every call: a
        500-file folder of 40 passages is 20,000 invocations, which takes minutes rather than seconds
        batched through the same underlying `model.embed(list)`.

        Blank and whitespace-only inputs are returned as None without touching the model, matching
        `embed()`: they have no meaning to embed, and a caller storing them would be storing junk.
        An empty batch is answered without loading the model at all, so a run with nothing to embed
        costs nothing.
        """
        wanted = [text.strip() for text in texts]
        results: list[list[float] | None] = [None] * len(wanted)
        batch = [text for text in wanted if text]
        if not batch:
            return results

        try:
            model = self._get_model()
            self._last_used_at = time.monotonic()
            vectors = list(model.embed(batch))
        except Exception:
            logger.warning("Embedding generation failed for a batch of %d", len(batch), exc_info=True)
            return results

        iterator = iter(vectors)
        for position, text in enumerate(wanted):
            if not text:
                continue
            vector = next(iterator, None)
            results[position] = vector.tolist() if vector is not None else None
        return results

    def release(self) -> bool:
        """Drop the loaded model and return whether there was one to drop.

        Verified to actually return the memory rather than only the reference: RSS goes
        from 603MB to 120MB, and the next embed() reloads in 0.72s.
        """
        if self._model is None:
            return False
        self._model = None
        self._last_used_at = None
        gc.collect()
        logger.info("Released the idle embedding model")
        return True

    def release_if_idle(self, idle_seconds: float = IDLE_RELEASE_SECONDS, now: float | None = None) -> bool:
        """Release the model if it has gone unused for `idle_seconds`."""
        if self._model is None or self._last_used_at is None:
            return False
        current = now if now is not None else time.monotonic()
        if current - self._last_used_at < idle_seconds:
            return False
        return self.release()


def cosine_similarity(a: list[float] | None, b: list[float] | None) -> float:
    """Cosine similarity clamped to [0.0, 1.0]; 0.0 if either vector is missing."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


@lru_cache
def get_embedding_service() -> EmbeddingService:
    """Return the process-wide cached EmbeddingService singleton."""
    return EmbeddingService()
