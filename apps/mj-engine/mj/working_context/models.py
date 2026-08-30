"""Domain models for short-term working context and conversational state."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.context.models import ActionRecord, ContextReference, DialogueTurn
from mj.domain.common import utc_now
from mj.entities.models import Entity, ResolvedRequest


class ContextSource(str, Enum):
    """Origin and trustworthiness categorization of contextual facts."""

    EXPLICIT_USER = "EXPLICIT_USER"
    INFERRED = "INFERRED"
    VERIFIED_TOOL_RESULT = "VERIFIED_TOOL_RESULT"


class WorkingContext(BaseModel):
    """Bounded, strongly-typed short-term working context representing dialogue state."""

    session_id: str = Field(..., description="Unique session identifier")
    conversation_id: str | None = Field(default=None, description="Active conversation identifier")
    current_turn: int = Field(default=0, ge=0, description="Current sequential turn index")

    # High-level focus and topic
    current_topic: str | None = Field(default=None, description="Active conversational subject/topic")
    active_subject: str | None = Field(default=None, description="Focused subject name")

    # Focused domain dimensions
    active_application: str | None = Field(default=None, description="Focused application (e.g. 'Chrome', 'Edge')")
    active_website: str | None = Field(default=None, description="Focused website/domain (e.g. 'YouTube', 'Google')")
    active_object: str | None = Field(default=None, description="Focused file, folder, item, or query target")
    active_location: str | None = Field(default=None, description="Focused filesystem location (e.g. 'Downloads')")
    active_search_query: str | None = Field(default=None, description="Most recent search query string")

    # Entity & Reference Collections
    current_entities: list[Entity] = Field(default_factory=list, description="Entities extracted from latest turn")
    recent_entities: list[Entity] = Field(
        default_factory=list, description="Ranked & bounded recent entities across conversation"
    )
    recent_references: list[ContextReference] = Field(
        default_factory=list, description="Bounded history of detected references"
    )
    recent_actions: list[ActionRecord] = Field(default_factory=list, description="Bounded conversational action hints")
    recent_turns: list[DialogueTurn] = Field(
        default_factory=list, description="Bounded recent exchanges with normalized inputs"
    )

    # Resolution & Ambiguity State
    unresolved_references: list[str] = Field(
        default_factory=list, description="References currently lacking unambiguous target"
    )
    ambiguous_references: list[dict[str, Any]] = Field(
        default_factory=list, description="Explicit ambiguous reference records with competing candidates"
    )

    # Utterance cache & source traceability
    last_user_input: str | None = Field(default=None, description="Raw/normalized text of last user turn")
    last_assistant_response: str | None = Field(default=None, description="Text of last assistant response")
    last_resolved_request: ResolvedRequest | None = Field(
        default=None, description="Full resolved request payload from latest turn"
    )
    fact_sources: dict[str, ContextSource] = Field(
        default_factory=dict, description="Traceability sources for active dimension values"
    )

    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Overall context understanding confidence score [0.0 - 1.0]",
    )
    created_at: datetime = Field(default_factory=utc_now, description="Context instantiation timestamp")
    updated_at: datetime = Field(default_factory=utc_now, description="Last update timestamp")

    def to_snapshot(self) -> dict[str, Any]:
        """Produce a safe, redacted JSON-serializable snapshot of the working context."""
        return {
            "session_id": self.session_id,
            "conversation_id": self.conversation_id,
            "current_turn": self.current_turn,
            "current_topic": self.current_topic,
            "active_application": self.active_application,
            "active_website": self.active_website,
            "active_object": self.active_object,
            "active_location": self.active_location,
            "active_search_query": self.active_search_query,
            "entity_count": len(self.recent_entities),
            "reference_count": len(self.recent_references),
            "action_count": len(self.recent_actions),
            "unresolved_count": len(self.unresolved_references),
            "ambiguous_count": len(self.ambiguous_references),
            "fact_sources": {k: v.value for k, v in self.fact_sources.items()},
            "confidence": self.confidence,
            "updated_at": self.updated_at.isoformat(),
        }

    def get_reasoning_context(self) -> dict[str, Any]:
        """Extract focused, clean context data prepared for consumption by future reasoning engine."""
        return {
            "session_id": self.session_id,
            "conversation_id": self.conversation_id,
            "current_turn": self.current_turn,
            "current_topic": self.current_topic,
            "active_application": self.active_application,
            "active_website": self.active_website,
            "active_object": self.active_object,
            "active_location": self.active_location,
            "active_search_query": self.active_search_query,
            "fact_sources": {k: v.value for k, v in self.fact_sources.items()},
            "current_entities": [e.model_dump() for e in self.current_entities],
            "recent_entities": [e.model_dump() for e in self.recent_entities],
            "recent_references": [r.model_dump() for r in self.recent_references],
            "recent_actions": [a.model_dump() for a in self.recent_actions],
            "unresolved_references": list(self.unresolved_references),
            "ambiguous_references": list(self.ambiguous_references),
            "last_user_input": self.last_user_input,
            "confidence": self.confidence,
        }
