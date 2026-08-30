"""Relevance scoring, priority hierarchy, and pruning mechanisms for working context entities."""

from mj.entities.models import Entity


def score_entity_relevance(
    entity: Entity,
    turn_distance: int = 0,
    is_active: bool = False,
    current_topic: str | None = None,
) -> float:
    """Calculate deterministic relevance score [0.0 - 1.0] for an entity based on recency, status, and topic.

    Priority hierarchy:
    1. Active objects, search queries, websites, applications (boosted)
    2. Recency (penalized by turn distance)
    3. Topic alignment
    4. Extraction confidence
    """
    recency_factor = max(0.10, 1.0 - (turn_distance * 0.15))
    confidence_factor = entity.confidence

    active_boost = 0.40 if is_active else 0.0
    topic_boost = 0.0
    if current_topic and current_topic.lower() in entity.normalized_value.lower():
        topic_boost = 0.20

    raw_score = (recency_factor * 0.40) + (confidence_factor * 0.20) + active_boost + topic_boost
    return round(min(1.0, max(0.0, raw_score)), 4)


def rank_and_prune_entities(
    entities: list[Entity],
    max_count: int,
    active_values: set[str] | None = None,
    current_topic: str | None = None,
) -> list[Entity]:
    """Deduplicate, rank, and prune entity list according to context priority."""
    if not entities:
        return []

    active_set = {v.lower().strip() for v in (active_values or set())}

    # Deduplicate in reverse order (preserving most recent occurrence)
    seen_keys: set[tuple[str, str]] = set()
    deduped_entities: list[tuple[Entity, int]] = []

    for idx, entity in enumerate(reversed(entities)):
        key = (entity.entity_type.value, entity.normalized_value.lower().strip())
        if key not in seen_keys:
            seen_keys.add(key)
            # idx represents turn distance from newest
            deduped_entities.append((entity, idx))

    # Score each entity
    scored_items: list[tuple[float, Entity]] = []
    for entity, distance in deduped_entities:
        is_active = entity.normalized_value.lower().strip() in active_set
        score = score_entity_relevance(
            entity=entity,
            turn_distance=distance,
            is_active=is_active,
            current_topic=current_topic,
        )
        scored_items.append((score, entity))

    # Sort descending by score, tie-break by original position (more recent first)
    scored_items.sort(key=lambda item: item[0], reverse=True)

    return [entity for _, entity in scored_items[:max_count]]
