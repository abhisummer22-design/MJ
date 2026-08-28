"""Unit tests for Entity Extraction & Reference Resolution (Phase 1 / Step 1.4)."""

import pytest

from mj.context import ContextManager
from mj.entities import (
    EntityExtractor,
    EntityService,
    EntityType,
    ResolvedRequest,
)
from mj.nlp import NLPService


@pytest.fixture
def entity_service() -> EntityService:
    """Fixture providing EntityService instance."""
    return EntityService()


@pytest.fixture
def nlp_service() -> NLPService:
    """Fixture providing NLPService instance."""
    return NLPService()


@pytest.fixture
def context_manager() -> ContextManager:
    """Fixture providing clean ContextManager instance."""
    return ContextManager()


# ==========================================
# 1. Direct Entity Extraction Tests
# ==========================================


def test_application_extraction(entity_service: EntityService):
    """Notepad / Chrome / Task Manager -> APPLICATION entities."""
    extractor = EntityExtractor()

    e1 = extractor.extract("Notepad kholo")
    assert any(e.entity_type == EntityType.APPLICATION and e.normalized_value == "Notepad" for e in e1)

    e2 = extractor.extract("Chrome open karo")
    assert any(e.entity_type == EntityType.APPLICATION and e.normalized_value == "Chrome" for e in e2)

    e3 = extractor.extract("Task Manager kholo")
    assert any(e.entity_type == EntityType.APPLICATION and e.normalized_value == "Task Manager" for e in e3)


def test_website_extraction(entity_service: EntityService):
    """YouTube / Google -> WEBSITE entities."""
    extractor = EntityExtractor()

    e1 = extractor.extract("YouTube kholo")
    assert any(e.entity_type == EntityType.WEBSITE and e.normalized_value == "YouTube" for e in e1)

    e2 = extractor.extract("Google par search karo")
    assert any(e.entity_type == EntityType.WEBSITE and e.normalized_value == "Google" for e in e2)


def test_file_folder_and_path_extraction(entity_service: EntityService):
    """Downloads mein MJ folder bana do -> Downloads (PATH) and MJ (FOLDER)."""
    extractor = EntityExtractor()

    e1 = extractor.extract("Downloads mein MJ folder bana do")
    assert any(e.entity_type == EntityType.PATH and e.normalized_value == "Downloads" for e in e1)
    assert any(e.entity_type == EntityType.FOLDER and e.normalized_value == "MJ" for e in e1)

    e2 = extractor.extract("report.pdf kholo")
    assert any(e.entity_type == EntityType.FILE and e.normalized_value == "report.pdf" for e in e2)


def test_search_query_extraction(entity_service: EntityService):
    """Arijit Singh search karo -> SEARCH_QUERY entity."""
    extractor = EntityExtractor()

    e1 = extractor.extract("Arijit Singh search karo")
    assert any(e.entity_type == EntityType.SEARCH_QUERY and "Arijit Singh" in e.normalized_value for e in e1)

    e2 = extractor.extract("YouTube par Arijit Singh search karo")
    assert any(e.entity_type == EntityType.WEBSITE and e.normalized_value == "YouTube" for e in e2)
    assert any(e.entity_type == EntityType.SEARCH_QUERY for e in e2)


def test_percentage_and_number_extraction(entity_service: EntityService):
    """Volume 30% karo -> PERCENTAGE entity."""
    extractor = EntityExtractor()

    e1 = extractor.extract("Volume 30% karo")
    assert any(e.entity_type == EntityType.PERCENTAGE and e.value == 30 and e.normalized_value == "30%" for e in e1)

    e2 = extractor.extract("Brightness 50 kar do")
    assert any(e.entity_type == EntityType.NUMBER and e.value == 50 for e in e2)


def test_person_and_email_extraction(entity_service: EntityService):
    """Rahul ko mail bhejo / rahul@example.com -> PERSON and EMAIL_RECIPIENT entities."""
    extractor = EntityExtractor()

    e1 = extractor.extract("Rahul ko mail bhejo")
    assert any(e.entity_type == EntityType.PERSON and e.normalized_value == "Rahul" for e in e1)

    e2 = extractor.extract("rahul@example.com ko mail bhejo")
    assert any(e.entity_type == EntityType.EMAIL_RECIPIENT and e.normalized_value == "rahul@example.com" for e in e2)


# ==========================================
# 2. Contextual Reference Resolution Tests
# ==========================================


def test_reference_to_application_resolution(
    nlp_service: NLPService,
    context_manager: ContextManager,
    entity_service: EntityService,
):
    """Previous: Chrome kholo -> Current: Usme YouTube kholo -> resolves 'usme' to Chrome."""
    session_id = "sess-ent-01"

    # Turn 1: User says "Chrome kholo"
    inp1 = nlp_service.normalize("Chrome kholo")
    ctx, _ = context_manager.record_user_turn(session_id, inp1)

    # Turn 2: User says "Usme YouTube kholo"
    inp2 = nlp_service.normalize("Usme YouTube kholo")
    ctx, refs2 = context_manager.record_user_turn(session_id, inp2)

    resolved_req = entity_service.resolve_request(inp2, context=ctx, references=refs2)
    assert len(resolved_req.entities) > 0  # YouTube (WEBSITE)
    assert any(e.entity_type == EntityType.WEBSITE and e.normalized_value == "YouTube" for e in resolved_req.entities)
    assert len(resolved_req.resolved_entities) == 1
    assert resolved_req.resolved_entities[0].entity_type == EntityType.APPLICATION
    assert resolved_req.resolved_entities[0].normalized_value == "Chrome"


def test_reference_to_folder_resolution(
    nlp_service: NLPService,
    context_manager: ContextManager,
    entity_service: EntityService,
):
    """Previous: Downloads kholo -> Current: Usme MJ folder banao -> resolves 'usme' to Downloads."""
    session_id = "sess-ent-02"

    # Turn 1: User says "Downloads folder kholo"
    inp1 = nlp_service.normalize("Downloads folder kholo")
    ctx, _ = context_manager.record_user_turn(session_id, inp1)

    # Turn 2: User says "Usme MJ folder banao"
    inp2 = nlp_service.normalize("Usme MJ folder banao")
    ctx, refs2 = context_manager.record_user_turn(session_id, inp2)

    resolved_req = entity_service.resolve_request(inp2, context=ctx, references=refs2)
    assert len(resolved_req.resolved_entities) == 1
    assert resolved_req.resolved_entities[0].normalized_value == "Downloads"


def test_ambiguous_reference_preservation(
    nlp_service: NLPService,
    context_manager: ContextManager,
    entity_service: EntityService,
):
    """Multiple open candidates -> 'Usko band karo' preserved as AMBIGUOUS."""
    session_id = "sess-ent-ambig"
    ctx = context_manager.get_or_create_context(session_id)
    ctx.active_candidates = ["Chrome", "Notepad"]

    inp = nlp_service.normalize("Usko band karo")
    ctx, refs = context_manager.record_user_turn(session_id, inp)

    resolved_req = entity_service.resolve_request(inp, context=ctx, references=refs)
    assert len(resolved_req.ambiguous_items) == 1
    assert resolved_req.ambiguous_items[0]["status"] == "AMBIGUOUS"
    assert set(resolved_req.ambiguous_items[0]["candidates"]) == {"Chrome", "Notepad"}
    assert len(resolved_req.resolved_entities) == 0


def test_ordinal_reference_resolution_and_missing_target(
    nlp_service: NLPService,
    context_manager: ContextManager,
    entity_service: EntityService,
):
    """'Pehla wala chalao' resolves when search query exists, flags unresolved when missing."""
    session_id = "sess-ent-ord"

    # 1. Without previous search query
    inp1 = nlp_service.normalize("Pehla wala chalao")
    ctx1, refs1 = context_manager.record_user_turn(session_id, inp1)
    req1 = entity_service.resolve_request(inp1, context=ctx1, references=refs1)
    assert len(req1.unresolved_items) == 1
    assert "pehla wala" in req1.unresolved_items[0]

    # 2. With previous search query
    inp2 = nlp_service.normalize("Arijit Singh search karo")
    context_manager.record_user_turn(session_id, inp2)

    inp3 = nlp_service.normalize("Pehla wala chalao")
    ctx3, refs3 = context_manager.record_user_turn(session_id, inp3)
    req3 = entity_service.resolve_request(inp3, context=ctx3, references=refs3)
    assert len(req3.resolved_entities) == 1
    assert req3.resolved_entities[0].normalized_value == "Arijit Singh"


# ==========================================
# 3. Negative & Non-Execution Tests
# ==========================================


def test_random_words_not_extracted_as_fake_entities(entity_service: EntityService):
    """Arbitrary text does not produce hallucinated entities."""
    extractor = EntityExtractor()
    entities = extractor.extract("kuch bhi random text bina context ke")
    assert len(entities) == 0


def test_resolved_request_serialization(nlp_service: NLPService, entity_service: EntityService):
    """ResolvedRequest serializes and deserializes cleanly to JSON."""
    inp = nlp_service.normalize("Open Notepad")
    resolved_req = entity_service.resolve_request(inp)
    json_str = resolved_req.model_dump_json()
    reloaded = ResolvedRequest.model_validate_json(json_str)

    assert reloaded.normalized_input.raw_text == "Open Notepad"
    assert len(reloaded.entities) == 1
    assert reloaded.entities[0].normalized_value == "Notepad"
