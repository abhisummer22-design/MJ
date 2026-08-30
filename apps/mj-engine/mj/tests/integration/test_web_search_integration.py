"""Integration tests verifying full architectural wiring of Web Search Adapter (Phase 2.15)."""

from typing import Any

import pytest

from mj.agent.controller import AgentController
from mj.agent.loop import AgentLoop
from mj.agent.models import AgentState, AgentStatus
from mj.decision.models import RouteType, TargetCapability
from mj.domain.enums import DecisionType, RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import (
    ActionOrchestrator,
    ExecutionContext,
    ToolDispatcher,
    register_execution_listener,
    unregister_execution_listener,
)
from mj.recovery.engine import RecoveryEngine
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    SideEffectType,
    ToolPolicy,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.tools.web.search.models import SearchResultItem, WebSearchResultData
from mj.tools.web.search.provider import BaseSearchProvider
from mj.tools.web.search.service import WebSearchService
from mj.tools.web.search_tool import WebSearchTool
from mj.verification.engine import VerificationEngine
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry


class ControlledIntegrationSearchProvider(BaseSearchProvider):
    """Controlled in-memory search provider for hermetic integration pipeline verification."""

    name: str = "controlled_provider"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: Any = None,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        return [
            SearchResultItem(
                title=f"Results for {query} - Official Docs",
                url="https://docs.python.org/3/library/asyncio.html",
                snippet=f"Comprehensive documentation and tutorials for {query}.",
                source_domain="docs.python.org",
                rank=1,
            ),
            SearchResultItem(
                title="Python Software Foundation",
                url="https://www.python.org/psf/",
                snippet="The PSF is the non-profit organization behind Python.",
                source_domain="python.org",
                rank=2,
            ),
        ][:max_results]


@pytest.mark.asyncio
async def test_full_pipeline_web_search_agent_controller():
    """Verify AgentController -> Reasoning -> WEB_SEARCH -> ToolRegistry -> web.search -> Verification -> Synthesis."""
    controlled_provider = ControlledIntegrationSearchProvider()
    search_service = WebSearchService(provider=controlled_provider)
    search_tool = WebSearchTool(service=search_service)

    registry = ToolRegistry()
    registry.register(search_tool)

    dispatcher = ToolDispatcher(registry=registry)
    permission_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=permission_engine, registry=registry)
    verification_engine = VerificationEngine(
        registry=get_default_verification_registry(),
        observer=SystemObserver(),
        evaluator=ResultEvaluator(),
    )
    recovery_engine = RecoveryEngine(registry=registry)

    controller = AgentController(
        tool_registry=registry,
        orchestrator=orchestrator,
        permission_engine=permission_engine,
        verification_engine=verification_engine,
        recovery_engine=recovery_engine,
    )

    events_captured = []

    async def listener(evt: dict[str, Any]) -> None:
        events_captured.append(evt)

    register_execution_listener(listener)

    try:
        # Prompt requiring web search
        user_prompt = "Web par Python asyncio documentation search karo"
        result = await controller.handle_user_request(
            user_input=user_prompt,
            session_id="session_web_integ",
            conversation_id="conv_web_integ",
        )

        # 1. Verify Task Status is COMPLETED and Verified
        assert result.status == AgentStatus.COMPLETED
        assert result.verified is True

        # 2. Verify Synthesis summary contains citations and results
        assert "Found 2 web search results" in result.summary
        assert "docs.python.org" in result.summary

        # 3. Verify event stream transitions:
        # AGENT_STARTED -> INTENT_DETECTED -> AGENT_STEP_STARTED -> TOOL_STARTED -> TOOL_COMPLETED -> VERIFYING -> AGENT_STEP_COMPLETED -> AGENT_COMPLETED
        event_types = [e.get("type") for e in events_captured]
        assert "AGENT_STARTED" in event_types
        assert "INTENT_DETECTED" in event_types
        assert "TOOL_STARTED" in event_types
        assert "TOOL_RESULT" in event_types
        assert "VERIFYING" in event_types
        assert "AGENT_COMPLETED" in event_types

    finally:
        unregister_execution_listener(listener)


@pytest.mark.asyncio
async def test_reasoning_to_web_search_routing():
    """Verify reasoning engine routes explicit search requests to WEB_SEARCH decision and resolves web.search tool."""
    controller = AgentController()

    queries = [
        "Latest AI news search karo",
        "Google par AIQA search karo",
        "Web par Python 3.13 official docs dhundho",
        "OpenAI ke baare mein latest news batao",
    ]

    for q in queries:
        norm = controller.nlp_service.normalize(q, "req_1", "sess_1")
        ctx, refs = controller.context_manager.record_user_turn("sess_1", norm)
        resolved = controller.entity_service.resolve_request(norm, ctx, refs)
        wc = controller.working_context_manager.update("sess_1", resolved, ctx)

        from mj.reasoning.models import ReasoningInput
        r_input = ReasoningInput(normalized_input=norm, working_context=wc, resolved_request=resolved)
        decision = await controller.reasoning_engine.reason(r_input)

        assert decision.decision_type == DecisionType.WEB_SEARCH

        route = controller.decision_router.route(decision, r_input)
        assert route.route_type == RouteType.WEB_SEARCH

        tool_name, tool_args = controller._resolve_tool_and_args(route, resolved, q)
        assert tool_name == "web.search"
        assert "query" in tool_args
        assert len(tool_args["query"]) > 0
