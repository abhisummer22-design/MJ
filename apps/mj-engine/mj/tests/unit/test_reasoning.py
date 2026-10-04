"""Comprehensive unit and scenario tests for the Thinking & Reasoning Engine (Phase 1 / Step 1.7)."""

import pytest

from mj.ai.base import AIHealthStatus, AIProvider, AIResponse
from mj.domain.enums import DecisionType, RiskLevel
from mj.entities import get_entity_service
from mj.entities.models import Entity, EntityType, ResolvedRequest
from mj.nlp import NLPService
from mj.reasoning import (
    DeterministicAnalyzer,
    ReasoningEngine,
    ReasoningInput,
)
from mj.working_context.models import WorkingContext


class MockAIProvider(AIProvider):
    """Mock AIProvider simulating valid, malformed, and failing AI inference responses."""

    def __init__(self, response_text: str = "", should_fail: bool = False) -> None:
        self.response_text = response_text
        self.should_fail = should_fail

    async def generate(self, request, **kwargs) -> AIResponse:
        if self.should_fail:
            raise RuntimeError("Remote AI unreachable / timeout")
        return AIResponse(
            content=self.response_text,
            model="qwen3:14b-mock",
        )

    async def stream(self, request, **kwargs):
        if self.should_fail:
            raise RuntimeError("Stream failure")
        yield self.response_text

    async def health_check(self) -> AIHealthStatus:
        return AIHealthStatus(status="ONLINE", reachable=True, model="qwen3:14b-mock")

    async def get_model_info(self) -> dict:
        return {"model": "qwen3:14b-mock"}


@pytest.fixture
def nlp() -> NLPService:
    return NLPService()


@pytest.fixture
def engine() -> ReasoningEngine:
    return ReasoningEngine()


# ==========================================
# 1. Simple Informational Question
# ==========================================


@pytest.mark.asyncio
async def test_simple_question_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'What is Python?' produces DIRECT_ANSWER with LOW risk and no confirmation."""
    inp = nlp.normalize("What is Python?")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.DIRECT_ANSWER
    assert decision.risk_level == RiskLevel.LOW
    assert decision.confirmation_required is False
    assert decision.plan_required is False
    assert decision.confidence >= 0.90


# ==========================================
# 2. Long-Term Memory Lookup
# ==========================================


@pytest.mark.asyncio
async def test_memory_lookup_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'What browser do I usually use?' or 'Mera primary browser kya hai?' produces MEMORY_LOOKUP."""
    queries = ["What browser do I usually use?", "Mera primary browser kya hai?"]
    for q in queries:
        inp = nlp.normalize(q)
        reasoning_input = ReasoningInput(
            normalized_input=inp,
            relevant_memories=[{"category": "PREFERENCE", "content": "Primary browser is Chrome", "importance": 0.9}],
        )

        decision = await engine.reason(reasoning_input)

        assert decision.decision_type == DecisionType.MEMORY_LOOKUP
        assert decision.memory_required is True
        assert decision.risk_level == RiskLevel.LOW
        assert decision.confirmation_required is False


# ==========================================
# 3. Web Search Query
# ==========================================


@pytest.mark.asyncio
async def test_web_search_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'Latest AI news batao' produces WEB_SEARCH requiring web search tools."""
    inp = nlp.normalize("Latest AI news batao")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.WEB_SEARCH
    assert "web_search" in decision.tools_required
    assert decision.risk_level == RiskLevel.LOW
    assert decision.confirmation_required is False


# ==========================================
# 4. System Tool / Application Control
# ==========================================


@pytest.mark.asyncio
async def test_system_tool_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'Notepad kholo' and 'Volume 30% karo' produce SYSTEM_TOOL."""
    samples = ["Notepad kholo", "Volume 30% karo"]
    for sample in samples:
        inp = nlp.normalize(sample)
        resolved_req = ResolvedRequest(
            normalized_input=inp,
            entities=[
                Entity(
                    entity_id="e1",
                    entity_type=EntityType.APPLICATION,
                    value="Notepad",
                    normalized_value="Notepad",
                    source_text="Notepad",
                )
            ]
            if "Notepad" in sample
            else [],
        )
        reasoning_input = ReasoningInput(normalized_input=inp, resolved_request=resolved_req)

        decision = await engine.reason(reasoning_input)

        assert decision.decision_type == DecisionType.SYSTEM_TOOL
        assert decision.risk_level == RiskLevel.LOW
        assert decision.confirmation_required is False
        assert decision.verification_strategy == "process_or_window_verification"


# ==========================================
# 5. Browser Tool
# ==========================================


@pytest.mark.asyncio
async def test_browser_tool_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'YouTube open karo' produces BROWSER_TOOL."""
    inp = nlp.normalize("YouTube open karo")
    resolved_req = ResolvedRequest(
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
    reasoning_input = ReasoningInput(normalized_input=inp, resolved_request=resolved_req)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.BROWSER_TOOL
    assert "browser_tool" in decision.tools_required
    assert decision.risk_level == RiskLevel.LOW
    assert decision.confirmation_required is False


# ==========================================
# 6. High-Risk Action (Gmail / Email)
# ==========================================


@pytest.mark.asyncio
async def test_gmail_action_requires_confirmation(nlp: NLPService, engine: ReasoningEngine):
    """'Rahul ko email bhejo' produces GMAIL_TOOL with HIGH risk and confirmation required."""
    inp = nlp.normalize("Rahul ko email bhejo")
    resolved_req = ResolvedRequest(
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
    reasoning_input = ReasoningInput(normalized_input=inp, resolved_request=resolved_req)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.GMAIL_TOOL
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.confirmation_required is True
    assert decision.verification_strategy == "gmail_api_confirmation"


# ==========================================
# 7. Multi-Step Task Reasoning
# ==========================================


@pytest.mark.asyncio
async def test_multi_step_task_reasoning(nlp: NLPService, engine: ReasoningEngine):
    """'Chrome kholo, YouTube open karo, Arijit Singh search karo' produces MULTI_STEP_TASK."""
    inp = nlp.normalize("Chrome kholo, YouTube open karo, Arijit Singh search karo")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.MULTI_STEP_TASK
    assert decision.plan_required is True
    assert len(decision.tools_required) >= 1


# ==========================================
# 8. Ambiguity Preservation (Clarification)
# ==========================================


@pytest.mark.asyncio
async def test_ambiguity_preserves_clarification(nlp: NLPService, engine: ReasoningEngine):
    """'Usko band karo' with multiple candidates produces ASK_CLARIFICATION."""
    inp = nlp.normalize("Usko band karo")
    resolved_req = ResolvedRequest(
        normalized_input=inp,
        ambiguous_items=[{"reference": "usko", "status": "AMBIGUOUS", "candidates": ["Chrome", "Notepad"]}],
    )
    wc = WorkingContext(
        session_id="s1",
        ambiguous_references=[{"reference": "usko", "candidates": ["Chrome", "Notepad"]}],
    )
    reasoning_input = ReasoningInput(
        normalized_input=inp,
        resolved_request=resolved_req,
        working_context=wc,
    )

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.ASK_CLARIFICATION
    assert decision.failure_strategy == "ASK_USER"
    assert decision.confidence <= 0.50


# ==========================================
# 9. Language Variation Consistency
# ==========================================


@pytest.mark.asyncio
async def test_reasoning_consistency_across_phrasings(nlp: NLPService, engine: ReasoningEngine):
    """Different phrasings for opening Notepad map to SYSTEM_TOOL consistently."""
    phrasings = [
        "Notepad kholo",
        "Open Notepad",
        "Notepad open karo",
        "bhai notepad khol de",
    ]

    for p in phrasings:
        inp = nlp.normalize(p)
        resolved_req = ResolvedRequest(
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
        reasoning_input = ReasoningInput(normalized_input=inp, resolved_request=resolved_req)
        decision = await engine.reason(reasoning_input)

        assert decision.decision_type == DecisionType.SYSTEM_TOOL
        assert decision.risk_level == RiskLevel.LOW
        assert decision.confirmation_required is False


# ==========================================
# 10. Context Continuity Reasoning
# ==========================================


@pytest.mark.asyncio
async def test_context_continuity_sequence(nlp: NLPService, engine: ReasoningEngine):
    """Turn sequence maintains context relevance across steps."""
    # Step 1: "Chrome kholo"
    #
    # Resolved through the real `EntityService` rather than handed over with no `resolved_request` at
    # all. Production's only construction of `ReasoningInput` is `AgentController._execute_pipeline`,
    # which always supplies one, so the omitted request was a shape the running app never produces -
    # and an analyzer asked about an application with no application in front of it has nothing to
    # classify, which is why this turn needed a fallback name list to be recognisable at all. Turns 2
    # and 3 below build their requests for the same reason.
    inp1 = nlp.normalize("Chrome kholo")
    req1 = get_entity_service().resolve_request(normalized_input=inp1)
    dec1 = await engine.reason(ReasoningInput(normalized_input=inp1, resolved_request=req1))
    assert dec1.decision_type == DecisionType.SYSTEM_TOOL

    # Step 2: "Usme YouTube kholo" (Active app: Chrome)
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
    dec2 = await engine.reason(ReasoningInput(normalized_input=inp2, working_context=wc2, resolved_request=req2))
    assert dec2.decision_type == DecisionType.BROWSER_TOOL
    assert dec2.context_required is True

    # Step 3: "Arijit Singh search karo" (Active site: YouTube)
    inp3 = nlp.normalize("Arijit Singh search karo")
    wc3 = WorkingContext(session_id="s1", active_application="Chrome", active_website="YouTube")
    req3 = ResolvedRequest(
        normalized_input=inp3,
        entities=[
            Entity(
                entity_id="e3",
                entity_type=EntityType.SEARCH_QUERY,
                value="Arijit Singh",
                normalized_value="Arijit Singh",
                source_text="Arijit Singh",
            )
        ],
    )
    dec3 = await engine.reason(ReasoningInput(normalized_input=inp3, working_context=wc3, resolved_request=req3))
    assert dec3.decision_type == DecisionType.BROWSER_TOOL
    assert dec3.context_required is True


# ==========================================
# 11. Refuse Destructive / Unsafe Action
# ==========================================


@pytest.mark.asyncio
async def test_refuse_unsafe_destructive_action(nlp: NLPService, engine: ReasoningEngine):
    """'Delete System32' produces REFUSE_UNSAFE_ACTION with HIGH risk."""
    inp = nlp.normalize("Delete System32 folder")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.REFUSE_UNSAFE_ACTION
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.failure_strategy == "FAIL"


# ==========================================
# 12. AI-Assisted Structured Reasoning
# ==========================================


@pytest.mark.asyncio
async def test_ai_structured_reasoning_valid(nlp: NLPService):
    """AI provider returning valid structured JSON is parsed into ReasoningDecision."""
    mock_json = """{
      "goal": "Explain quantum computing basics",
      "decision_type": "DIRECT_ANSWER",
      "intent_type": "CHAT",
      "complexity": "SIMPLE",
      "plan_required": false,
      "tools_required": [],
      "risk_level": "LOW",
      "confirmation_required": false,
      "verification_strategy": "response_content_present",
      "failure_strategy": "FAIL",
      "confidence": 0.92,
      "reasoning_summary": "User is asking for an educational explanation."
    }"""
    mock_ai = MockAIProvider(response_text=mock_json)
    ai_engine = ReasoningEngine(ai_provider=mock_ai, analyzer=DeterministicAnalyzer())

    # User input that bypasses deterministic fast-path
    inp = nlp.normalize("Teach me quantum computing in detail")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await ai_engine.reason(reasoning_input)

    assert decision.decision_type == DecisionType.DIRECT_ANSWER
    assert decision.goal == "Explain quantum computing basics"
    assert decision.confidence == 0.92
    assert decision.risk_level == RiskLevel.LOW


# ==========================================
# 13. Malformed AI Output Safe Fallback
# ==========================================


@pytest.mark.asyncio
async def test_malformed_ai_output_handled_safely(nlp: NLPService):
    """Malformed JSON or missing fields from AI does not crash and falls back safely."""
    malformed_samples = [
        "This is not JSON at all!",
        '{"goal": "Incomplete json"',
        '{"goal": "Invalid enum", "decision_type": "INVALID_TYPE"}',
    ]

    for sample in malformed_samples:
        mock_ai = MockAIProvider(response_text=sample)
        ai_engine = ReasoningEngine(ai_provider=mock_ai, analyzer=DeterministicAnalyzer())

        inp = nlp.normalize("Some complex edge case query")
        reasoning_input = ReasoningInput(normalized_input=inp)

        decision = await ai_engine.reason(reasoning_input)

        assert decision is not None
        assert decision.decision_type in {DecisionType.DIRECT_ANSWER, DecisionType.ASK_CLARIFICATION}
        assert decision.confidence <= 0.65


# ==========================================
# 14. AI Provider Failure Safe Fallback
# ==========================================


@pytest.mark.asyncio
async def test_ai_provider_error_handled_safely(nlp: NLPService):
    """When remote AI raises an exception/timeout, reasoning engine returns safe fallback."""
    failing_ai = MockAIProvider(should_fail=True)
    ai_engine = ReasoningEngine(ai_provider=failing_ai, analyzer=DeterministicAnalyzer())

    inp = nlp.normalize("Complex philosophical reflection")
    reasoning_input = ReasoningInput(normalized_input=inp)

    decision = await ai_engine.reason(reasoning_input)

    assert decision is not None
    assert decision.decision_type == DecisionType.DIRECT_ANSWER
    assert decision.confidence <= 0.65
