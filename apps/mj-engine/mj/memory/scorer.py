"""Deterministic scoring and relevance ranking for retrieved long-term memories."""

import re
from datetime import UTC, datetime

from mj.memory.models import MemorySource
from mj.memory.policy import SOURCE_TRUST_MAP
from mj.persistence.models.memory import MemoryRecord


def calculate_lexical_overlap(query: str, target: str) -> float:
    """Calculate token overlap ratio [0.0 - 1.0] between query and target string."""
    q_tokens = {t.lower().strip() for t in re.findall(r"\b\w{2,}\b", query) if len(t.strip()) >= 2}
    if not q_tokens:
        return 0.0

    target_tokens = {t.lower().strip() for t in re.findall(r"\b\w{2,}\b", target) if len(t.strip()) >= 2}
    if not target_tokens:
        return 0.0

    intersection = q_tokens.intersection(target_tokens)
    return len(intersection) / len(q_tokens)


def score_memory_relevance(
    memory: MemoryRecord,
    query: str,
    now: datetime | None = None,
) -> float:
    """Calculate combined relevance score [0.0 - 1.0] for ranking.

    Score Components:
    - Lexical Token Overlap (40%)
    - Memory Importance (30%)
    - Source Trust Weight (15%)
    - Recency Factor (15%)
    """
    current_time = now or datetime.now(UTC)

    # 1. Lexical Overlap Score
    combined_target = f"{memory.content} {memory.normalized_content} {memory.category}"
    overlap = calculate_lexical_overlap(query, combined_target)

    # 2. Importance Score
    importance = max(0.0, min(1.0, memory.importance))

    # 3. Source Trust Weight
    try:
        source_enum = MemorySource(memory.source)
    except ValueError:
        source_enum = MemorySource.SYSTEM_DERIVED
    trust = SOURCE_TRUST_MAP.get(source_enum, 0.50)

    # 4. Recency Score (Decay over 30 days)
    updated = memory.updated_at
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    age_seconds = max(0.0, (current_time - updated).total_seconds())
    age_days = age_seconds / 86400.0
    recency = max(0.10, 1.0 - (age_days / 30.0))

    final_score = (overlap * 0.40) + (importance * 0.30) + (trust * 0.15) + (recency * 0.15)
    return round(min(1.0, max(0.0, final_score)), 4)


def rank_memories(
    memories: list[MemoryRecord],
    query: str,
    limit: int = 10,
    now: datetime | None = None,
) -> list[MemoryRecord]:
    """Score, sort, and return top-N most relevant memories."""
    if not memories:
        return []

    scored = [(score_memory_relevance(m, query, now=now), m) for m in memories]

    # Sort descending by score, tie-break by updated_at
    scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)

    return [m for _, m in scored[:limit]]
