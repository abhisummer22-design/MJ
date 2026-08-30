"""End-to-End production-wiring test for Web Search Adapter (Phase 2.15)."""

from typing import Any

import pytest

from mj.agent.controller import AgentController
from mj.agent.models import AgentStatus
from mj.domain.enums import DecisionType, RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import (
    ActionOrchestrator,
    ExecutionContext,
    ToolDispatcher,
)
from mj.recovery.engine import RecoveryEngine
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
    SideEffectType,
    ToolPolicy,
)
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


class E2EControlledWebSearchProvider(BaseSearchProvider):
    """Hermetic controlled search provider for reliable CI/CD E2E testing."""

    name: str = "duckduckgo_controlled"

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
                title=f"Official Updates: {query}",
                url="https://docs.python.org/3.13/whatsnew/",
                snippet=f"Latest release documentation and performance improvements for {query}.",
                source_domain="docs.python.org",
                rank=1,
            ),
            SearchResultItem(
                title="Python Enhancement Proposals",
                url="https://peps.python.org/",
                snippet="Index of Python Enhancement Proposals and future roadmap.",
                source_domain="peps.python.org",
                rank=2,
            ),
        ][:max_results]


@pytest.mark.asyncio
async def test_production_wiring_e2e_web_search():
    """Verify REAL AGENT CONTROLLER -> REAL REASONING -> WEB_SEARCH -> REAL TOOL REGISTRY -> REAL PERMISSION -> REAL WEB.SEARCH TOOL -> REAL VERIFICATION -> REAL TASK -> REAL SYNTHESIS."""
    controlled_provider = E2EControlledWebSearchProvider()
    search_service = WebSearchService(provider=controlled_provider)
    search_tool = WebSearchTool(service=search_service)

    registry = ToolRegistry()
    registry.register(search_tool)

    permission_engine = PermissionEngine()
    dispatcher = ToolDispatcher(registry=registry)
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

    # 1. Execute via top-level user prompt
    user_prompt = "Google par Python 3.13 release notes search karo"
    agent_result = await controller.handle_user_request(
        user_input=user_prompt,
        session_id="session_e2e_web",
        conversation_id="conv_e2e_web",
    )

    # 2. Assert pipeline completed and verified
    assert agent_result.status == AgentStatus.COMPLETED
    assert agent_result.verified is True

    # 3. Assert structured synthesis in final summary
    assert "Found 2 web search results" in agent_result.summary
    assert "docs.python.org" in agent_result.summary
    assert "https://docs.python.org/3.13/whatsnew/" in agent_result.summary
