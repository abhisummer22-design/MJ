"""Central entity extraction and reference resolution service."""

from functools import lru_cache

from mj.context.models import ContextReference, ConversationContext
from mj.entities.extractor import EntityExtractor
from mj.entities.models import Entity, ResolvedRequest
from mj.entities.resolver import EntityReferenceResolver
from mj.nlp.models import NormalizedInput


class EntityService:
    """Orchestrator for deterministic entity extraction and contextual reference resolution."""

    def __init__(
        self,
        extractor: EntityExtractor | None = None,
        resolver: EntityReferenceResolver | None = None,
    ) -> None:
        self.extractor = extractor or EntityExtractor()
        self.resolver = resolver or EntityReferenceResolver()

    def extract_entities(self, text: str) -> list[Entity]:
        """Extract typed entities directly from input text."""
        return self.extractor.extract(text)

    def resolve_request(
        self,
        normalized_input: NormalizedInput,
        context: ConversationContext | None = None,
        references: list[ContextReference] | None = None,
    ) -> ResolvedRequest:
        """Extract direct entities, resolve contextual references, and return unified ResolvedRequest."""
        # 1. Extract direct entities from user text
        direct_entities = self.extract_entities(normalized_input.normalized_text)

        # 2. Collect references
        active_refs = references or []

        # 3. Resolve references to concrete entities
        resolved_entities, unresolved_items, ambiguous_items = self.resolver.resolve(
            references=active_refs,
            direct_entities=direct_entities,
            context=context,
        )

        # 4. Calculate overall understanding confidence
        overall_confidence = normalized_input.confidence
        if ambiguous_items:
            overall_confidence = min(overall_confidence, 0.50)
        elif unresolved_items:
            overall_confidence = min(overall_confidence, 0.70)

        return ResolvedRequest(
            normalized_input=normalized_input,
            entities=direct_entities,
            references=active_refs,
            resolved_entities=resolved_entities,
            unresolved_items=unresolved_items,
            ambiguous_items=ambiguous_items,
            confidence=overall_confidence,
        )


@lru_cache
def get_entity_service() -> EntityService:
    """Return cached singleton instance of EntityService."""
    return EntityService()
