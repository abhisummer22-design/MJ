"""Long-Term Memory Foundation Module (Phase 1 / Step 1.6)."""

from mj.memory.capture import run_turn_memory
from mj.memory.extractor import MemoryExtractor
from mj.memory.manager import MemoryManager, get_memory_manager
from mj.memory.models import MemoryCandidate, MemoryItem, MemorySaveOutcome, MemorySource, MemoryStatus
from mj.memory.policy import (
    CASUAL_CHAT_PATTERNS,
    SENSITIVE_PATTERNS,
    SOURCE_TRUST_MAP,
    contains_sensitive_data,
    evaluate_memory_policy,
    is_casual_chat,
)
from mj.memory.scorer import calculate_lexical_overlap, rank_memories, score_memory_relevance
from mj.memory.service import MemoryService

__all__ = [
    "CASUAL_CHAT_PATTERNS",
    "SENSITIVE_PATTERNS",
    "SOURCE_TRUST_MAP",
    "MemoryCandidate",
    "MemoryExtractor",
    "MemoryItem",
    "MemoryManager",
    "MemorySaveOutcome",
    "MemoryService",
    "MemorySource",
    "MemoryStatus",
    "calculate_lexical_overlap",
    "contains_sensitive_data",
    "evaluate_memory_policy",
    "get_memory_manager",
    "is_casual_chat",
    "rank_memories",
    "run_turn_memory",
    "score_memory_relevance",
]
