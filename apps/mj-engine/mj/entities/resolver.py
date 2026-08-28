"""Reference-to-Entity resolution module connecting conversational references to concrete entity objects."""

import uuid
from typing import Any

from mj.context.models import ContextReference, ConversationContext, ResolutionStatus
from mj.entities.models import Entity, EntityType


class EntityReferenceResolver:
    """Binds ContextReference objects to concrete, typed resolved Entity instances."""

    def resolve(
        self,
        references: list[ContextReference],
        direct_entities: list[Entity],
        context: ConversationContext | None,
    ) -> tuple[list[Entity], list[str], list[dict[str, Any]]]:
        """Resolve references against context and return (resolved_entities, unresolved_items, ambiguous_items)."""
        resolved_entities: list[Entity] = []
        unresolved_items: list[str] = []
        ambiguous_items: list[dict[str, Any]] = []

        if not references or not context:
            return resolved_entities, unresolved_items, ambiguous_items

        for ref in references:
            if ref.status == ResolutionStatus.RESOLVED and ref.resolved_target:
                # 1. Container / Application Reference ("usme" -> "Chrome")
                if ref.raw_reference.lower() in {"usme", "isme", "inside", "there", "in it"}:
                    if context.active_website and ref.resolved_target == context.active_website:
                        resolved_entities.append(
                            Entity(
                                entity_id=f"ent-res-{uuid.uuid4().hex[:8]}",
                                entity_type=EntityType.WEBSITE,
                                value=ref.resolved_target,
                                normalized_value=ref.resolved_target,
                                source_text=ref.raw_reference,
                                confidence=ref.confidence,
                                attributes={"resolved_from": "container_reference"},
                            )
                        )
                    elif context.active_application and ref.resolved_target == context.active_application:
                        resolved_entities.append(
                            Entity(
                                entity_id=f"ent-res-{uuid.uuid4().hex[:8]}",
                                entity_type=EntityType.APPLICATION,
                                value=ref.resolved_target,
                                normalized_value=ref.resolved_target,
                                source_text=ref.raw_reference,
                                confidence=ref.confidence,
                                attributes={"resolved_from": "container_reference"},
                            )
                        )
                    else:
                        resolved_entities.append(
                            Entity(
                                entity_id=f"ent-res-{uuid.uuid4().hex[:8]}",
                                entity_type=EntityType.PATH,
                                value=ref.resolved_target,
                                normalized_value=ref.resolved_target,
                                source_text=ref.raw_reference,
                                confidence=ref.confidence,
                                attributes={"resolved_from": "container_reference"},
                            )
                        )

                # 2. Ordinal Result Reference ("pehla wala" -> "Arijit Singh")
                elif ref.raw_reference.lower() in {"pehla wala", "pehla", "first one", "last one"}:
                    resolved_entities.append(
                        Entity(
                            entity_id=f"ent-res-{uuid.uuid4().hex[:8]}",
                            entity_type=EntityType.SEARCH_QUERY,
                            value=ref.resolved_target,
                            normalized_value=ref.resolved_target,
                            source_text=ref.raw_reference,
                            confidence=ref.confidence,
                            attributes={"resolved_from": "ordinal_reference", "ordinal": "first"},
                        )
                    )

                # 3. Object Reference ("usko" -> target)
                else:
                    resolved_entities.append(
                        Entity(
                            entity_id=f"ent-res-{uuid.uuid4().hex[:8]}",
                            entity_type=EntityType.APPLICATION,
                            value=ref.resolved_target,
                            normalized_value=ref.resolved_target,
                            source_text=ref.raw_reference,
                            confidence=ref.confidence,
                            attributes={"resolved_from": "object_reference"},
                        )
                    )

            elif ref.status == ResolutionStatus.AMBIGUOUS:
                ambiguous_items.append(
                    {
                        "reference": ref.raw_reference,
                        "status": "AMBIGUOUS",
                        "candidates": ref.candidate_targets,
                    }
                )

            elif ref.status in {ResolutionStatus.NOT_FOUND, ResolutionStatus.UNRESOLVED}:
                unresolved_items.append(ref.raw_reference)

        return resolved_entities, unresolved_items, ambiguous_items
