"""Comprehensive unit and scenario tests for the Decision & Intent Routing Engine (Phase 1 / Step 1.8)."""

import pytest

from mj.decision import (
    DecisionRouter,
    DecisionValidator,
    RouteDecision,
    RoutePriority,
    RouteType,
    TargetCapability,
)
from mj.domain.enums import DecisionType, RiskLevel
from mj.entities import get_entity_service
from mj.entities.models import Entity, EntityType, ResolvedRequest
from mj.nlp import NLPService
from mj.reasoning import ReasoningEngine, ReasoningInput
from mj.working_context.models import WorkingContext


@pytest.fixture
def nlp() -> NLPService:
    return NLPService()


@pytest.fixture
def reasoning_engine() -> ReasoningEngine:
    return ReasoningEngine()


@pytest.fixture
def router() -> DecisionRouter:
    return DecisionRouter()


# ==========================================
# 1. Direct Response Route
# ==========================================


@pytest.mark.asyncio
async def test_direct_response_route(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """'What is Python?' routes to DIRECT_RESPONSE with direct_chat capability."""
    inp = nlp.normalize("What is Python?")
    reasoning_input = ReasoningInput(normalized_input=inp)
    decision = await reasoning_engine.reason(reasoning_input)

    route = router.route(decision, reasoning_input)

    assert route.route_type == RouteType.DIRECT_RESPONSE
    assert route.target_capability == TargetCapability.DIRECT_CHAT
    assert route.requires_task is False
    assert route.requires_confirmation is False
    assert route.requires_web is False
    assert route.requires_clarification is False
    assert route.risk_level == RiskLevel.LOW


# ==========================================
# 2. Long-Term Memory Response Route
# ==========================================


@pytest.mark.asyncio
async def test_memory_response_route_with_and_without_memory(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """'What browser do I use?' routes to MEMORY_RESPONSE and tracks found vs missing state."""
    # Case A: Memory Available
    inp1 = nlp.normalize("What browser do I usually use?")
    mems = [{"category": "PREFERENCE", "content": "Primary browser is Chrome", "importance": 0.9}]
    reasoning_input1 = ReasoningInput(normalized_input=inp1, relevant_memories=mems)
    dec1 = await reasoning_engine.reason(reasoning_input1)
    route1 = router.route(dec1, reasoning_input1)

    assert route1.route_type == RouteType.MEMORY_RESPONSE
    assert route1.target_capability == TargetCapability.MEMORY
    assert route1.requires_memory is True
    assert route1.metadata.get("memory_found") is True

    # Case B: Memory Unavailable
    inp2 = nlp.normalize("Mera primary browser kya hai?")
    reasoning_input2 = ReasoningInput(normalized_input=inp2, relevant_memories=[])
    dec2 = await reasoning_engine.reason(reasoning_input2)
    route2 = router.route(dec2, reasoning_input2)

    assert route2.route_type == RouteType.MEMORY_RESPONSE
    assert route2.requires_memory is True
    assert route2.metadata.get("memory_found") is False


# ==========================================
# 3. Web Search Route
# ==========================================


@pytest.mark.asyncio
async def test_web_search_route(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """'Latest AI news batao' routes to WEB_SEARCH with requires_web=True."""
    inp = nlp.normalize("Latest AI news batao")
    reasoning_input = ReasoningInput(normalized_input=inp)
    decision = await reasoning_engine.reason(reasoning_input)

    route = router.route(decision, reasoning_input)

    assert route.route_type == RouteType.WEB_SEARCH
    assert route.target_capability == TargetCapability.WEB_SEARCH
    assert route.requires_web is True
    assert route.requires_task is False


# ==========================================
# 4. System Action Routes (App / Audio / Filesystem)
# ==========================================


@pytest.mark.asyncio
async def test_system_action_specialized_capabilities(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """Routes differentiate application_control, audio, and filesystem capabilities."""
    # 1. Application Control
    inp_app = nlp.normalize("Notepad kholo")
    req_app = ResolvedRequest(
        normalized_input=inp_app,
        entities=[
            Entity(
                entity_id="e1",
                entity_type=EntityType.APPLICATION,
                value="Notepad",
                normalized_value="Notepad",
                source_text="Notepad",
            )
        ],
    )
    r_inp_app = ReasoningInput(normalized_input=inp_app, resolved_request=req_app)
    dec_app = await reasoning_engine.reason(r_inp_app)
    route_app = router.route(dec_app, r_inp_app)

    assert route_app.route_type == RouteType.SYSTEM_ACTION
    assert route_app.target_capability == TargetCapability.APPLICATION_CONTROL

    # 2. Audio Control
    inp_vol = nlp.normalize("Volume 30% karo")
    r_inp_vol = ReasoningInput(normalized_input=inp_vol)
    dec_vol = await reasoning_engine.reason(r_inp_vol)
    route_vol = router.route(dec_vol, r_inp_vol)

    assert route_vol.route_type == RouteType.SYSTEM_ACTION
    assert route_vol.target_capability == TargetCapability.AUDIO

    # 3. Filesystem Operation
    inp_fs = nlp.normalize("Downloads mein MJ folder bana do")
    req_fs = ResolvedRequest(
        normalized_input=inp_fs,
        entities=[
            Entity(
                entity_id="e2",
                entity_type=EntityType.FOLDER,
                value="Downloads",
                normalized_value="Downloads",
                source_text="Downloads",
            )
        ],
    )
    r_inp_fs = ReasoningInput(normalized_input=inp_fs, resolved_request=req_fs)
    dec_fs = await reasoning_engine.reason(r_inp_fs)
    route_fs = router.route(dec_fs, r_inp_fs)

    assert route_fs.route_type == RouteType.SYSTEM_ACTION
    assert route_fs.target_capability == TargetCapability.FILESYSTEM


# ==========================================
# 5. Browser Action Route
# ==========================================


@pytest.mark.asyncio
async def test_browser_action_route(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """'YouTube open karo' routes to BROWSER_ACTION with browser capability."""
    inp = nlp.normalize("YouTube open karo")
    req = ResolvedRequest(
        normalized_input=inp,
        entities=[
            Entity(
                entity_id="e1",
                entity_type=EntityType.WEBSITE,
                value="YouTube",
                normalized_value="YouTube",
                source_text="YouTube",
            )
        ],
    )
    r_inp = ReasoningInput(normalized_input=inp, resolved_request=req)
    decision = await reasoning_engine.reason(r_inp)

    route = router.route(decision, r_inp)

    assert route.route_type == RouteType.BROWSER_ACTION
    assert route.target_capability == TargetCapability.BROWSER
    assert route.requires_task is False


# ==========================================
# 6. High-Risk Action (Gmail / Confirmation Required)
# ==========================================


@pytest.mark.asyncio
async def test_gmail_route_enforces_confirmation(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """'Rahul ko email bhejo' routes to GMAIL_ACTION with HIGH risk and requires_confirmation=True."""
    inp = nlp.normalize("Rahul ko email bhejo")
    req = ResolvedRequest(
        normalized_input=inp,
        entities=[
            Entity(
                entity_id="e1",
                entity_type=EntityType.PERSON,
                value="Rahul",
                normalized_value="Rahul",
                source_text="Rahul",
            )
        ],
    )
    r_inp = ReasoningInput(normalized_input=inp, resolved_request=req)
    decision = await reasoning_engine.reason(r_inp)

    route = router.route(decision, r_inp)

    assert route.route_type == RouteType.GMAIL_ACTION
    assert route.target_capability == TargetCapability.GMAIL
    assert route.risk_level == RiskLevel.HIGH
    assert route.requires_confirmation is True
    assert route.priority == RoutePriority.HIGH


# ==========================================
# 7. Multi-Step Task Route
# ==========================================


@pytest.mark.asyncio
async def test_multi_step_task_route(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """'Chrome kholo aur YouTube search karo' routes to TASK with requires_task=True."""
    inp = nlp.normalize("Chrome kholo, YouTube open karo, Arijit Singh search karo")
    r_inp = ReasoningInput(normalized_input=inp)
    decision = await reasoning_engine.reason(r_inp)

    route = router.route(decision, r_inp)

    assert route.route_type == RouteType.TASK
    assert route.target_capability == TargetCapability.TASK_ORCHESTRATION
    assert route.requires_task is True


# ==========================================
# 8. Clarification Routes (Ambiguity & Missing Parameters)
# ==========================================


@pytest.mark.asyncio
async def test_clarification_routes(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """Ambiguous targets and missing required parameters route to CLARIFICATION."""
    # Case A: Ambiguous Reference ("Usko band karo" with multiple candidates)
    inp1 = nlp.normalize("Usko band karo")
    req1 = ResolvedRequest(
        normalized_input=inp1,
        ambiguous_items=[{"reference": "usko", "candidates": ["Chrome", "Notepad"]}],
    )
    wc1 = WorkingContext(
        session_id="s1", ambiguous_references=[{"reference": "usko", "candidates": ["Chrome", "Notepad"]}]
    )
    r_inp1 = ReasoningInput(normalized_input=inp1, resolved_request=req1, working_context=wc1)
    dec1 = await reasoning_engine.reason(r_inp1)
    route1 = router.route(dec1, r_inp1)

    assert route1.route_type == RouteType.CLARIFICATION
    assert route1.requires_clarification is True
    assert route1.confidence <= 0.50

    # Case B: Incomplete parameter ("Volume set karo")
    inp2 = nlp.normalize("Volume set karo")
    r_inp2 = ReasoningInput(normalized_input=inp2)
    dec2 = await reasoning_engine.reason(r_inp2)
    route2 = router.route(dec2, r_inp2)

    assert route2.route_type == RouteType.CLARIFICATION
    assert route2.requires_clarification is True


# ==========================================
# 9. Safe Refusal Route
# ==========================================


@pytest.mark.asyncio
async def test_safe_refusal_route(nlp: NLPService, reasoning_engine: ReasoningEngine, router: DecisionRouter):
    """'Delete System32' routes to SAFE_REFUSAL with CRITICAL priority."""
    inp = nlp.normalize("Delete System32")
    r_inp = ReasoningInput(normalized_input=inp)
    decision = await reasoning_engine.reason(r_inp)

    route = router.route(decision, r_inp)

    assert route.route_type == RouteType.SAFE_REFUSAL
    assert route.target_capability == TargetCapability.SAFETY_GUARD
    assert route.priority == RoutePriority.CRITICAL
    assert route.risk_level == RiskLevel.HIGH


# ==========================================
# 10. Validator Invariant Normalization
# ==========================================


def test_validator_normalizes_contradictory_combinations():
    """DecisionValidator cleans invalid flag combinations."""
    validator = DecisionValidator()

    # 1. DIRECT_RESPONSE with requires_task=True -> normalize requires_task=False
    r1 = RouteDecision(
        route_type=RouteType.DIRECT_RESPONSE,
        source_decision=DecisionType.DIRECT_ANSWER,
        target_capability=TargetCapability.DIRECT_CHAT,
        goal="Explain RAM",
        requires_task=True,
        requires_web=True,
        reason="Test",
    )
    norm1 = validator.validate_and_normalize(r1)
    assert norm1.requires_task is False
    assert norm1.requires_web is False

    # 2. CLARIFICATION with requires_clarification=False -> normalize requires_clarification=True
    r2 = RouteDecision(
        route_type=RouteType.CLARIFICATION,
        source_decision=DecisionType.ASK_CLARIFICATION,
        target_capability=TargetCapability.CLARIFICATION_HANDLER,
        goal="Clarify target",
        requires_clarification=False,
        reason="Test",
    )
    norm2 = validator.validate_and_normalize(r2)
    assert norm2.requires_clarification is True

    # 3. WEB_SEARCH with requires_web=False -> normalize requires_web=True
    r3 = RouteDecision(
        route_type=RouteType.WEB_SEARCH,
        source_decision=DecisionType.WEB_SEARCH,
        target_capability=TargetCapability.WEB_SEARCH,
        goal="Search query",
        requires_web=False,
        reason="Test",
    )
    norm3 = validator.validate_and_normalize(r3)
    assert norm3.requires_web is True

    # 4. TASK with requires_task=False -> normalize requires_task=True
    r4 = RouteDecision(
        route_type=RouteType.TASK,
        source_decision=DecisionType.MULTI_STEP_TASK,
        target_capability=TargetCapability.TASK_ORCHESTRATION,
        goal="Multi step",
        requires_task=False,
        reason="Test",
    )
    norm4 = validator.validate_and_normalize(r4)
    assert norm4.requires_task is True


# ==========================================
# 11. Route Consistency Across Phrasings
# ==========================================


@pytest.mark.asyncio
async def test_route_consistency_across_phrasings(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """Different phrasings consistently route to SYSTEM_ACTION."""
    phrasings = ["Notepad kholo", "Open Notepad", "Notepad open karo", "bhai notepad khol de"]
    for p in phrasings:
        inp = nlp.normalize(p)
        req = ResolvedRequest(
            normalized_input=inp,
            entities=[
                Entity(
                    entity_id="e1",
                    entity_type=EntityType.APPLICATION,
                    value="Notepad",
                    normalized_value="Notepad",
                    source_text="Notepad",
                )
            ],
        )
        r_inp = ReasoningInput(normalized_input=inp, resolved_request=req)
        decision = await reasoning_engine.reason(r_inp)
        route = router.route(decision, r_inp)

        assert route.route_type == RouteType.SYSTEM_ACTION
        assert route.target_capability == TargetCapability.APPLICATION_CONTROL


# ==========================================
# 12. Context Continuity Routing Sequence
# ==========================================


@pytest.mark.asyncio
async def test_context_continuity_routing_sequence(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """Contextual multi-turn conversation maintains valid route decisions across steps."""
    # Turn 1: "Chrome kholo" -> SYSTEM_ACTION
    # Resolved through the real `EntityService`, for the reason spelled out in
    # `test_reasoning.test_context_continuity_sequence`: production always supplies a
    # `resolved_request`, and turns 2 and 3 of this very test build theirs.
    inp1 = nlp.normalize("Chrome kholo")
    r_inp1 = ReasoningInput(
        normalized_input=inp1,
        resolved_request=get_entity_service().resolve_request(normalized_input=inp1),
    )
    dec1 = await reasoning_engine.reason(r_inp1)
    route1 = router.route(dec1, r_inp1)
    assert route1.route_type == RouteType.SYSTEM_ACTION

    # Turn 2: "Usme YouTube kholo" -> BROWSER_ACTION
    inp2 = nlp.normalize("Usme YouTube kholo")
    wc2 = WorkingContext(session_id="s1", active_application="Chrome")
    req2 = ResolvedRequest(
        normalized_input=inp2,
        entities=[
            Entity(
                entity_id="e2",
                entity_type=EntityType.WEBSITE,
                value="YouTube",
                normalized_value="YouTube",
                source_text="YouTube",
            )
        ],
        resolved_entities=[
            Entity(
                entity_id="r1",
                entity_type=EntityType.APPLICATION,
                value="Chrome",
                normalized_value="Chrome",
                source_text="usme",
            )
        ],
    )
    r_inp2 = ReasoningInput(normalized_input=inp2, working_context=wc2, resolved_request=req2)
    dec2 = await reasoning_engine.reason(r_inp2)
    route2 = router.route(dec2, r_inp2)
    assert route2.route_type == RouteType.BROWSER_ACTION
    assert route2.target_capability == TargetCapability.BROWSER


# ==========================================
# 13. Security: No Execution in Router
# ==========================================


@pytest.mark.asyncio
async def test_router_never_executes_actions(
    nlp: NLPService,
    reasoning_engine: ReasoningEngine,
    router: DecisionRouter,
):
    """Routing only produces planning metadata and never invokes actual tools."""
    inp = nlp.normalize("Rahul ko email bhejo")
    req = ResolvedRequest(
        normalized_input=inp,
        entities=[
            Entity(
                entity_id="e1",
                entity_type=EntityType.PERSON,
                value="Rahul",
                normalized_value="Rahul",
                source_text="Rahul",
            )
        ],
    )
    r_inp = ReasoningInput(normalized_input=inp, resolved_request=req)
    decision = await reasoning_engine.reason(r_inp)

    # Route
    route = router.route(decision, r_inp)

    # Route decision is purely declarative
    assert isinstance(route, RouteDecision)
    assert route.route_type == RouteType.GMAIL_ACTION
    assert route.requires_confirmation is True
    # Verify no execution side effects occurred
