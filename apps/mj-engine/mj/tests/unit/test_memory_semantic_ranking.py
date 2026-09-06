"""Unit tests for semantic (embedding-based) memory ranking, using synthetic vectors so
these run fast and deterministically without loading the real local embedding model."""

from datetime import UTC, datetime

from mj.memory.embeddings import cosine_similarity
from mj.memory.models import MemorySource
from mj.memory.scorer import rank_memories, score_memory_relevance
from mj.persistence.models.memory import MemoryRecord


def _make_memory(content: str, embedding: list[float] | None, importance: float = 0.5) -> MemoryRecord:
    return MemoryRecord(
        id=f"mem_{content[:8]}",
        category="FACT",
        content=content,
        normalized_content=content.lower(),
        importance=importance,
        source=MemorySource.USER_EXPLICIT.value,
        status="ACTIVE",
        confidence=1.0,
        embedding=embedding,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


def test_cosine_similarity_identical_vectors():
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0


def test_cosine_similarity_orthogonal_vectors():
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0


def test_cosine_similarity_missing_vector_returns_zero():
    assert cosine_similarity(None, [1.0, 0.0]) == 0.0
    assert cosine_similarity([1.0, 0.0], None) == 0.0


def test_cosine_similarity_mismatched_dimensions_returns_zero():
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0


def test_score_uses_semantic_similarity_when_both_embeddings_present():
    """A memory whose embedding closely matches the query embedding scores higher than
    a lexically-similar but semantically-unrelated memory, once both have vectors."""
    query_embedding = [1.0, 0.0]
    close_memory = _make_memory("Primary browser is Chrome.", embedding=[0.99, 0.01])
    far_memory = _make_memory("Primary browser is Chrome too.", embedding=[0.0, 1.0])

    close_score = score_memory_relevance(close_memory, query="what browser", query_embedding=query_embedding)
    far_score = score_memory_relevance(far_memory, query="what browser", query_embedding=query_embedding)

    assert close_score > far_score


def test_score_falls_back_to_lexical_when_memory_has_no_embedding():
    """A memory stored before embeddings existed (embedding=None) isn't unfairly
    penalized to zero semantic score - it falls back to the original lexical formula."""
    memory_no_embedding = _make_memory("Primary browser is Chrome.", embedding=None, importance=0.9)
    score = score_memory_relevance(memory_no_embedding, query="browser", query_embedding=[1.0, 0.0])
    # Same as the pure-lexical weighting (overlap 40% + importance 30% + trust 15% + recency 15%)
    fallback_score = score_memory_relevance(memory_no_embedding, query="browser", query_embedding=None)
    assert score == fallback_score
    assert score > 0.0


def test_rank_memories_orders_by_semantic_similarity():
    query_embedding = [1.0, 0.0]
    unrelated = _make_memory("User location is Delhi.", embedding=[0.0, 1.0], importance=0.5)
    related = _make_memory("Mera pasandida browser Chrome hai.", embedding=[0.98, 0.02], importance=0.5)

    ranked = rank_memories(
        memories=[unrelated, related],
        query="what browser do I use",
        query_embedding=query_embedding,
    )

    assert ranked[0].id == related.id
