"""Strongly typed domain models for entities and resolved requests."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.context.models import ContextReference
from mj.nlp.models import NormalizedInput


class EntityType(str, Enum):
    """Categorization of extracted entity types."""

    APPLICATION = "APPLICATION"
    WEBSITE = "WEBSITE"
    FILE = "FILE"
    FOLDER = "FOLDER"
    PATH = "PATH"
    SEARCH_QUERY = "SEARCH_QUERY"
    EMAIL_RECIPIENT = "EMAIL_RECIPIENT"
    EMAIL_SUBJECT = "EMAIL_SUBJECT"
    EMAIL_ID = "EMAIL_ID"
    SONG = "SONG"
    VIDEO = "VIDEO"
    PERSON = "PERSON"
    LOCATION = "LOCATION"
    NUMBER = "NUMBER"
    PERCENTAGE = "PERCENTAGE"
    DATE = "DATE"
    TIME = "TIME"
    DURATION = "DURATION"
    OTHER = "OTHER"


class Entity(BaseModel):
    """Strongly typed representation of an extracted entity."""

    entity_id: str = Field(..., description="Unique entity identifier")
    entity_type: EntityType = Field(..., description="Classification category of entity")
    value: Any = Field(..., description="Raw extracted value")
    normalized_value: str = Field(..., description="Standardized canonical representation")
    source_text: str = Field(..., description="Original raw text substring from input")
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Entity extraction confidence [0.0 - 1.0]. Note: Confidence != Execution Permission.",
    )
    position_start: int | None = Field(default=None, description="Start index in normalized text")
    position_end: int | None = Field(default=None, description="End index in normalized text")
    attributes: dict[str, Any] = Field(default_factory=dict, description="Supplementary structured properties")


class ResolvedRequest(BaseModel):
    """Combined structured representation of NLP input, extracted entities, and resolved references."""

    normalized_input: NormalizedInput = Field(..., description="Underlying normalized user input DTO")
    entities: list[Entity] = Field(default_factory=list, description="Directly extracted entities from utterance")
    references: list[ContextReference] = Field(
        default_factory=list, description="Contextual references found in utterance"
    )
    resolved_entities: list[Entity] = Field(
        default_factory=list,
        description="Entities derived through contextual reference resolution",
    )
    unresolved_items: list[str] = Field(
        default_factory=list,
        description="References or items that could not be resolved against context",
    )
    ambiguous_items: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Ambiguous reference records with multiple unresolved candidates",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Overall request understanding confidence [0.0 - 1.0]",
    )
