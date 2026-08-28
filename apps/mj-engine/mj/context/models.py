"""Domain models for conversational context, dialogue turns, and references."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field

from mj.domain.common import ConversationID, SessionID, utc_now
from mj.nlp.models import NormalizedInput


class ReferenceType(str, Enum):
    """Categorization of referenced entity style."""

    OBJECT = "OBJECT"
    APPLICATION = "APPLICATION"
    WEBSITE = "WEBSITE"
    LOCATION = "LOCATION"
    RESULT = "RESULT"
    PREVIOUS_ACTION = "PREVIOUS_ACTION"
    PREVIOUS_REQUEST = "PREVIOUS_REQUEST"
    UNKNOWN = "UNKNOWN"


class ResolutionStatus(str, Enum):
    """Resolution status of a conversational reference."""

    UNRESOLVED = "UNRESOLVED"
    RESOLVED = "RESOLVED"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"


class ContextEventType(str, Enum):
    """Lifecycle event types within conversation context tracking."""

    CONTEXT_CREATED = "CONTEXT_CREATED"
    CONTEXT_UPDATED = "CONTEXT_UPDATED"
    SUBJECT_CHANGED = "SUBJECT_CHANGED"
    REFERENCE_DETECTED = "REFERENCE_DETECTED"
    REFERENCE_RESOLVED = "REFERENCE_RESOLVED"
    REFERENCE_AMBIGUOUS = "REFERENCE_AMBIGUOUS"
    CONTEXT_EXPIRED = "CONTEXT_EXPIRED"


class ContextReference(BaseModel):
    """Represents anaphoric or demonstrative reference detected in user utterance."""

    raw_reference: str = Field(
        ..., min_length=1, description="Raw reference word/phrase (e.g. 'usme', 'usko', 'pehla wala')"
    )
    ref_type: ReferenceType = Field(default=ReferenceType.UNKNOWN, description="Target entity category")
    source_turn: int = Field(default=1, ge=1, description="Turn index where reference appeared")
    candidate_targets: list[str] = Field(
        default_factory=list, description="Candidate entities that could match reference"
    )
    resolved_target: str | None = Field(default=None, description="Explicit resolved target entity if high confidence")
    status: ResolutionStatus = Field(default=ResolutionStatus.UNRESOLVED, description="Current resolution state")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Resolution confidence score [0.0 - 1.0]")


class DialogueTurn(BaseModel):
    """Individual conversational exchange turn."""

    turn_id: str = Field(..., min_length=1, description="Unique turn identifier")
    turn_number: int = Field(..., ge=1, description="Sequential dialogue turn index")
    user_text: str = Field(..., min_length=1, description="Normalized or raw user input text")
    normalized_input: NormalizedInput | None = Field(default=None, description="Associated normalized NLP input")
    assistant_text: str | None = Field(default=None, description="Assistant reply text for this turn")
    active_subject: str | None = Field(default=None, description="Active topic/subject during this turn")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of turn creation")


class ActionRecord(BaseModel):
    """Lightweight historical conversational action memo."""

    action_text: str = Field(..., min_length=1, description="Action summary (e.g. 'open Chrome')")
    target: str | None = Field(default=None, description="Target entity of the action")
    timestamp: datetime = Field(default_factory=utc_now, description="Timestamp when action occurred")


class ConversationContext(BaseModel):
    """Full continuous conversational context state for a session."""

    session_id: SessionID = Field(default="default-session", description="Associated session identifier")
    conversation_id: ConversationID | None = Field(default=None, description="Associated active conversation ID")
    current_topic: str | None = Field(default=None, description="Active high-level dialogue topic")
    active_subject: str | None = Field(default=None, description="Currently focused subject or application")
    active_application: str | None = Field(
        default=None, description="Active software application (e.g. 'Chrome', 'Notepad')"
    )
    active_website: str | None = Field(default=None, description="Active web portal or domain (e.g. 'YouTube')")
    active_object: str | None = Field(default=None, description="Active entity, query, or file object")
    active_candidates: list[str] = Field(default_factory=list, description="Currently active or open entity candidates")
    last_user_input: str | None = Field(default=None, description="Most recent user utterance text")
    last_assistant_response: str | None = Field(default=None, description="Most recent assistant response text")
    last_command: str | None = Field(default=None, description="Most recent imperative command string")
    recent_turns: list[DialogueTurn] = Field(
        default_factory=list, description="Bounded chronological recent dialogue turns"
    )
    recent_references: list[ContextReference] = Field(default_factory=list, description="Recent reference resolutions")
    recent_actions: list[ActionRecord] = Field(default_factory=list, description="Recent conversational action records")
    created_at: datetime = Field(default_factory=utc_now, description="Context instantiation timestamp")
    updated_at: datetime = Field(default_factory=utc_now, description="Last update timestamp")
