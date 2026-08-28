"""Unit tests for Human Interaction & Conversational Context Engine (Phase 1 / Step 1.3)."""

import pytest

from mj.context import (
    ContextManager,
    ReferenceResolver,
    ReferenceType,
    ResolutionStatus,
)
from mj.nlp.models import NormalizedInput


@pytest.fixture
def context_manager() -> ContextManager:
    """Fixture providing clean ContextManager instance."""
    return ContextManager()


# ==========================================
# 1. Context Creation & Basic Properties
# ==========================================


def test_context_creation(context_manager: ContextManager):
    """Context is initialized with clean state for new session."""
    ctx = context_manager.get_or_create_context(session_id="sess-create-test")
    assert ctx.session_id == "sess-create-test"
    assert ctx.active_subject is None
    assert ctx.active_application is None
    assert len(ctx.recent_turns) == 0


# ==========================================
# 2. Sequential Turn & Subject Tracking
# ==========================================


def test_sequential_dialogue_turns_and_subject_tracking(context_manager: ContextManager):
    """Sequential user & assistant turns track active subject and history."""
    session_id = "sess-flow-01"

    # Turn 1: User says "Chrome kholo"
    input1 = NormalizedInput(
        raw_text="Chrome kholo",
        normalized_text="Chrome kholo",
        is_command=True,
    )
    ctx, refs1 = context_manager.record_user_turn(session_id, input1)
    assert ctx.active_subject == "Chrome"
    assert ctx.active_application == "Chrome"
    assert len(ctx.recent_turns) == 1
    assert ctx.recent_turns[0].turn_number == 1
    assert len(refs1) == 0

    # Assistant replies
    context_manager.record_assistant_turn(session_id, "Chrome open kar diya.")
    assert ctx.recent_turns[0].assistant_text == "Chrome open kar diya."

    # Turn 2: User says "Usme YouTube kholo"
    input2 = NormalizedInput(
        raw_text="Usme YouTube kholo",
        normalized_text="Usme YouTube kholo",
        is_command=True,
    )
    ctx, refs2 = context_manager.record_user_turn(session_id, input2)
    assert len(ctx.recent_turns) == 2
    assert len(refs2) == 1
    assert refs2[0].raw_reference == "usme"
    assert refs2[0].resolved_target == "Chrome"
    assert refs2[0].status == ResolutionStatus.RESOLVED
    assert ctx.active_website == "YouTube"
    assert ctx.active_subject == "YouTube"


# ==========================================
# 3. Reference Detection & Resolution
# ==========================================


def test_reference_detection_and_resolution(context_manager: ContextManager):
    """Pronouns, container references, and ordinal references resolve accurately."""
    resolver = ReferenceResolver()

    # Detect various reference styles
    refs_usme = resolver.detect_references("Usme video chalao", turn_number=1)
    assert len(refs_usme) == 1
    assert refs_usme[0].raw_reference == "usme"
    assert refs_usme[0].ref_type == ReferenceType.APPLICATION

    refs_pehla = resolver.detect_references("Pehla wala play karo", turn_number=2)
    assert len(refs_pehla) == 1
    assert refs_pehla[0].raw_reference == "pehla wala"
    assert refs_pehla[0].ref_type == ReferenceType.RESULT

    refs_usko = resolver.detect_references("Usko band karo", turn_number=3)
    assert len(refs_usko) == 1
    assert refs_usko[0].raw_reference == "usko"
    assert refs_usko[0].ref_type == ReferenceType.OBJECT


def test_search_and_ordinal_resolution(context_manager: ContextManager):
    """Arijit Singh search -> Pehla wala chalao resolves to search target."""
    session_id = "sess-search-test"

    # 1. Search Arijit Singh
    inp1 = NormalizedInput(
        raw_text="Arijit Singh search karo",
        normalized_text="Arijit Singh search karo",
        is_command=True,
    )
    ctx, _ = context_manager.record_user_turn(session_id, inp1)
    assert ctx.active_object == "Arijit Singh"

    # 2. Pehla wala chalao
    inp2 = NormalizedInput(
        raw_text="Pehla wala chalao",
        normalized_text="Pehla wala chalao",
        is_command=True,
    )
    ctx, refs = context_manager.record_user_turn(session_id, inp2)
    assert len(refs) == 1
    assert refs[0].raw_reference == "pehla wala"
    assert refs[0].status == ResolutionStatus.RESOLVED
    assert refs[0].resolved_target == "Arijit Singh"


# ==========================================
# 4. Ambiguity Handling
# ==========================================


def test_ambiguous_reference_preserved_without_guessing(context_manager: ContextManager):
    """When multiple open candidates exist, 'usko' remains AMBIGUOUS with candidate list."""
    session_id = "sess-ambiguous"
    ctx = context_manager.get_or_create_context(session_id)
    ctx.active_candidates = ["Chrome", "Notepad"]

    inp = NormalizedInput(
        raw_text="Usko band karo",
        normalized_text="Usko band karo",
        is_command=True,
    )
    ctx, refs = context_manager.record_user_turn(session_id, inp)
    assert len(refs) == 1
    assert refs[0].raw_reference == "usko"
    assert refs[0].status == ResolutionStatus.AMBIGUOUS
    assert refs[0].resolved_target is None
    assert set(refs[0].candidate_targets) == {"Chrome", "Notepad"}


# ==========================================
# 5. User Correction Handling
# ==========================================


def test_user_correction_supersedes_active_application(context_manager: ContextManager):
    """Explicit correction 'Nahi, Edge kholo' replaces previous active application."""
    session_id = "sess-correction"

    # 1. User says "Chrome kholo"
    inp1 = NormalizedInput(raw_text="Chrome kholo", normalized_text="Chrome kholo", is_command=True)
    ctx, _ = context_manager.record_user_turn(session_id, inp1)
    assert ctx.active_application == "Chrome"

    # 2. User corrects: "Nahi, Edge kholo"
    inp2 = NormalizedInput(raw_text="Nahi, Edge kholo", normalized_text="Nahi, Edge kholo", is_command=True)
    ctx, _ = context_manager.record_user_turn(session_id, inp2)
    assert ctx.active_application == "Edge"
    assert ctx.active_subject == "Edge"
    assert ctx.active_candidates == ["Edge"]


# ==========================================
# 6. Context Window Bounded Limits & Clear
# ==========================================


def test_context_window_bounding_and_clear(context_manager: ContextManager):
    """Context preserves only the most recent N turns and supports clearing."""
    session_id = "sess-bound-test"

    # Add 15 turns
    for i in range(1, 16):
        inp = NormalizedInput(
            raw_text=f"Turn message {i}",
            normalized_text=f"Turn message {i}",
        )
        context_manager.record_user_turn(session_id, inp)

    ctx = context_manager.get_or_create_context(session_id)
    assert len(ctx.recent_turns) == 10  # Bounded to CONTEXT_MAX_TURNS
    assert ctx.recent_turns[-1].user_text == "Turn message 15"
    assert ctx.recent_turns[0].user_text == "Turn message 6"

    # Clear context
    context_manager.clear_context(session_id)
    new_ctx = context_manager.get_or_create_context(session_id)
    assert len(new_ctx.recent_turns) == 0
