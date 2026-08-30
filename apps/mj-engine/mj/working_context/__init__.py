"""Working Context & Conversation Intelligence Module (Phase 1 / Step 1.5)."""

from mj.working_context.builder import WorkingContextBuilder
from mj.working_context.manager import WorkingContextManager, get_working_context_manager
from mj.working_context.models import ContextSource, WorkingContext
from mj.working_context.policy import (
    CONTEXT_MAX_ACTIONS,
    CONTEXT_MAX_ENTITIES,
    CONTEXT_MAX_REFERENCES,
    CONTEXT_MAX_TOPICS,
    CONTEXT_MAX_TURNS,
    CORRECTION_MARKERS,
    TOPIC_CONTINUATION_MARKERS,
    TOPIC_SHIFT_MARKERS,
)
from mj.working_context.ranking import rank_and_prune_entities, score_entity_relevance

__all__ = [
    "CONTEXT_MAX_ACTIONS",
    "CONTEXT_MAX_ENTITIES",
    "CONTEXT_MAX_REFERENCES",
    "CONTEXT_MAX_TOPICS",
    "CONTEXT_MAX_TURNS",
    "CORRECTION_MARKERS",
    "TOPIC_CONTINUATION_MARKERS",
    "TOPIC_SHIFT_MARKERS",
    "ContextSource",
    "WorkingContext",
    "WorkingContextBuilder",
    "WorkingContextManager",
    "get_working_context_manager",
    "rank_and_prune_entities",
    "score_entity_relevance",
]
