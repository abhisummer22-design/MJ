"""Comprehensive unit and scenario tests for Short-Term Working Context (Phase 1 / Step 1.5)."""

import json

import pytest

from mj.context import ContextManager
from mj.entities import EntityService
from mj.nlp import NLPService
from mj.working_context import (
    CONTEXT_MAX_ACTIONS,
    CONTEXT_MAX_ENTITIES,
    CONTEXT_MAX_REFERENCES,
    CONTEXT_MAX_TURNS,
    ContextSource,
    WorkingContext,
    WorkingContextManager,
)


@pytest.fixture
def pipeline():
    """Fixture providing initialized NLP, Context, Entity, and WorkingContext managers."""
    nlp = NLPService()
    ctx_mgr = ContextManager()
    entity_svc = EntityService()
    wc_mgr = WorkingContextManager()

    def process_turn(session_id: str, text: str) -> WorkingContext:
        normalized = nlp.normalize(raw_text=text, session_id=session_id)
        conv_ctx, refs = ctx_mgr.record_user_turn(session_id=session_id, normalized_input=normalized)
        resolved = entity_svc.resolve_request(normalized_input=normalized, context=conv_ctx, references=refs)
        working_ctx = wc_mgr.update(session_id=session_id, resolved_request=resolved, conversation_context=conv_ctx)
        return working_ctx

    return process_turn, wc_mgr, ctx_mgr


# ==========================================
# 1. Scenario A: Multi-Dimensional Domain Focus
# ==========================================


def test_scenario_a_multi_dimensional_focus(pipeline):
    """Chrome kholo -> Usme YouTube kholo -> Arijit Singh search karo.

    All four dimensions (app, website, object, query) must coexist simultaneously.
    """
    process_turn, _, _ = pipeline
    session_id = "scenario-a-sess"

    # Turn 1
    ctx1 = process_turn(session_id, "Chrome kholo")
    assert ctx1.active_application == "Chrome"
    assert ctx1.fact_sources.get("active_application") == ContextSource.EXPLICIT_USER

    # Turn 2
    ctx2 = process_turn(session_id, "Usme YouTube kholo")
    assert ctx2.active_application == "Chrome"
    assert ctx2.active_website == "YouTube"

    # Turn 3
    ctx3 = process_turn(session_id, "Arijit Singh search karo")
    assert ctx3.active_application == "Chrome"
    assert ctx3.active_website == "YouTube"
    assert "Arijit Singh" in str(ctx3.active_object)
    assert "Arijit Singh" in str(ctx3.active_search_query)


# ==========================================
# 2. Scenario B: Location and Folder Context
# ==========================================


def test_scenario_b_location_and_folder_creation(pipeline):
    """Downloads kholo -> Usme MJ folder bana do.

    active_location and active_object are tracked without touching filesystem.
    """
    process_turn, _, _ = pipeline
    session_id = "scenario-b-sess"

    # Turn 1
    ctx1 = process_turn(session_id, "Downloads kholo")
    assert ctx1.active_location == "Downloads"

    # Turn 2
    ctx2 = process_turn(session_id, "Downloads mein MJ folder bana do")
    assert ctx2.active_location == "Downloads"
    assert ctx2.active_object == "MJ"


# ==========================================
# 3. Scenario C: Ambiguity Preservation
# ==========================================


def test_scenario_c_ambiguity_preservation(pipeline):
    """Open Chrome and Notepad -> Usko band karo -> Ambiguity preserved with no guessing."""
    process_turn, _, _ = pipeline
    session_id = "scenario-c-sess"

    # Turn 1: Establish multiple candidate applications
    process_turn(session_id, "Chrome kholo")
    process_turn(session_id, "Notepad kholo")

    # Turn 2: Ambiguous anaphoric reference
    ctx = process_turn(session_id, "Usko band karo")

    assert len(ctx.ambiguous_references) >= 1
    candidates = ctx.ambiguous_references[0].get("candidates", [])
    assert "Chrome" in candidates or "Notepad" in candidates
    assert ctx.confidence <= 0.50


# ==========================================
# 4. Scenario D: Explicit Correction Overrides Stale State
# ==========================================


def test_scenario_d_explicit_correction(pipeline):
    """Chrome -> Nahi, Edge kholo -> Usme YouTube kholo.

    Explicit correction overrides Chrome with Edge.
    """
    process_turn, _, _ = pipeline
    session_id = "scenario-d-sess"

    # Turn 1
    process_turn(session_id, "Chrome kholo")

    # Turn 2: User explicitly corrects
    ctx2 = process_turn(session_id, "Nahi, Edge kholo")
    assert ctx2.active_application == "Edge"

    # Turn 3: Subsequent turn operates on corrected app
    ctx3 = process_turn(session_id, "Usme YouTube kholo")
    assert ctx3.active_application == "Edge"
    assert ctx3.active_website == "YouTube"


# ==========================================
# 5. Topic Tracking & Topic Switching Tests
# ==========================================


def test_topic_continuity_and_switching(pipeline):
    """AIQA dashboard -> Uske bugs batao (continuous) -> Waise weather batao (switched)."""
    process_turn, _, _ = pipeline
    session_id = "topic-sess"

    # Turn 1: Initial subject
    ctx1 = process_turn(session_id, "AIQA ka dashboard batao")
    assert ctx1.current_topic is not None
    assert "AIQA" in ctx1.current_topic or "Dashboard" in ctx1.current_topic

    initial_topic = ctx1.current_topic

    # Turn 2: Pronoun follow-up maintains topic
    ctx2 = process_turn(session_id, "Uske bugs batao")
    assert ctx2.current_topic == initial_topic

    # Turn 3: Topic switch cue
    ctx3 = process_turn(session_id, "Waise weather batao")
    assert ctx3.current_topic is not None
    assert "Weather" in ctx3.current_topic


# ==========================================
# 6. Context Bounds and Pruning Tests
# ==========================================


def test_context_bounds_and_pruning(pipeline):
    """Exceeding max bounds prunes in-memory collections to configured limits."""
    process_turn, _, _ = pipeline
    session_id = "bounds-sess"

    # Feed 15 distinct turns
    for i in range(1, 16):
        ctx = process_turn(session_id, f"Open app_{i} and search query_{i}")

    assert len(ctx.recent_turns) <= CONTEXT_MAX_TURNS
    assert len(ctx.recent_entities) <= CONTEXT_MAX_ENTITIES
    assert len(ctx.recent_references) <= CONTEXT_MAX_REFERENCES
    assert len(ctx.recent_actions) <= CONTEXT_MAX_ACTIONS


# ==========================================
# 7. Unresolved References & Negative Tests
# ==========================================


def test_unresolved_reference_without_context(pipeline):
    """Anaphoric reference with zero antecedent remains UNRESOLVED."""
    process_turn, _, _ = pipeline
    session_id = "negative-sess"

    ctx = process_turn(session_id, "Usme gaana chalao")
    assert len(ctx.unresolved_references) >= 1
    assert "usme" in ctx.unresolved_references


def test_ordinal_reference_without_candidates(pipeline):
    """'Pehla wala' with no candidates remains UNRESOLVED without guessing."""
    process_turn, _, _ = pipeline
    session_id = "negative-ord-sess"

    ctx = process_turn(session_id, "Pehla wala open karo")
    assert len(ctx.unresolved_references) >= 1


# ==========================================
# 8. Serialization & Snapshot Tests
# ==========================================


def test_working_context_serialization_and_snapshot(pipeline):
    """WorkingContext serializes to JSON cleanly and restores identically."""
    process_turn, wc_mgr, _ = pipeline
    session_id = "serial-sess"

    ctx = process_turn(session_id, "Chrome kholo")
    wc_mgr.record_assistant_response(session_id, "Chrome opened successfully.")

    # 1. Pydantic model_dump & json round-trip
    data_dict = ctx.model_dump()
    json_str = json.dumps(data_dict, default=str)
    assert "Chrome" in json_str

    # 2. Snapshot
    snap = wc_mgr.snapshot(session_id)
    assert snap["session_id"] == session_id
    assert snap["active_application"] == "Chrome"
    assert "updated_at" in snap

    # 3. Reasoning Context
    reasoning_ctx = wc_mgr.get_reasoning_context(session_id)
    assert reasoning_ctx["session_id"] == session_id
    assert reasoning_ctx["active_application"] == "Chrome"
    assert "current_entities" in reasoning_ctx


# ==========================================
# 9. Context Reset / Clear Isolation
# ==========================================


def test_working_context_clear(pipeline):
    """clear() resets in-memory context cleanly."""
    process_turn, wc_mgr, _ = pipeline
    session_id = "clear-sess"

    process_turn(session_id, "Chrome kholo")
    assert wc_mgr.get(session_id) is not None

    wc_mgr.clear(session_id)
    assert wc_mgr.get(session_id) is None
    snap = wc_mgr.snapshot(session_id)
    assert snap["status"] == "EMPTY"


# ==========================================
# 10. Persistence Separation Test
# ==========================================


@pytest.mark.asyncio
async def test_working_context_pruning_does_not_affect_sqlite():
    """Clearing or pruning in-memory working context never alters SQLite persistent messages."""
    from mj.persistence.database import DatabaseManager
    from mj.persistence.service import PersistenceService

    db_manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await db_manager.init_db()

    session_id = "db-isolation-sess"
    async with db_manager.session() as db:
        service = PersistenceService(db)
        conv = await service.resolve_active_conversation(session_id=session_id)
        for i in range(15):
            await service.append_message(
                conversation_id=conv.id,
                role="user" if i % 2 == 0 else "assistant",
                content=f"Message {i}",
            )

    # In-memory working context
    wc_mgr = WorkingContextManager()
    wc_mgr.create(session_id=session_id)
    assert wc_mgr.get(session_id) is not None

    # Clear in-memory working context
    wc_mgr.clear(session_id=session_id)
    assert wc_mgr.get(session_id) is None

    # Verify SQLite still has all 15 messages intact
    async with db_manager.session() as db:
        service = PersistenceService(db)
        _, msgs = await service.get_session_messages(session_id=session_id, limit=50)
        assert len(msgs) == 15
    await db_manager.close()
