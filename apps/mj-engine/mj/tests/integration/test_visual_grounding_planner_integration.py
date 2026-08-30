"""Integration tests for Phase 2.18 Visual Grounding & Agentic Browser Planning."""

import pytest
from fastapi.testclient import TestClient

from mj.agent.controller import AgentController
from mj.agent.models import AgentStatus
from mj.main import create_app
from mj.tools.registry import get_default_tool_registry
from mj.tools.web.browser.goal_planner import BrowserGoalPlanner
from mj.tools.web.browser.planner_models import PlanStatus


@pytest.fixture
def api_client():
    app = create_app()
    token = app.state.token_manager.token
    return TestClient(app, headers={"X-MJ-Token": token})


# ==========================================
# 1. AgentController Multi-Step Planning Integration
# ==========================================


@pytest.mark.asyncio
async def test_agent_controller_executes_multi_step_browser_goal(monkeypatch):
    """1. AgentController plans and executes multi-step YouTube goal using BrowserGoalPlanner."""
    registry = get_default_tool_registry()

    async def mock_execute_plan(plan, context, dry_run=False):
        plan.status = PlanStatus.COMPLETED
        plan.summary = f"Executed {len(plan.steps)} steps for {plan.goal}"
        return plan

    planner = BrowserGoalPlanner(registry=registry)
    monkeypatch.setattr(planner, "execute_plan", mock_execute_plan)

    controller = AgentController(tool_registry=registry, browser_planner=planner)
    res = await controller.handle_user_request(
        "YouTube par Arijit Singh ka latest song chalao",
        session_id="int_sess_1",
    )

    assert res.status == AgentStatus.COMPLETED
    assert "Executed 4 steps" in res.summary
    assert res.metadata.get("steps_count") == 4


# ==========================================
# 2. REST API Integration Endpoints
# ==========================================


def test_api_browser_plan_creation_endpoint(api_client):
    """2. POST /web/browser/plan creates structured browser goal plan."""
    response = api_client.post(
        "/web/browser/plan?goal=YouTube%20par%20Arijit%20Singh%20song%20chalao&execute=false",
        headers={"X-API-Key": "test-key"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "plan_id" in data
    assert data["status"] == "PLANNING"
    assert len(data["steps"]) == 4
    assert data["steps"][0]["tool_name"] == "browser.open"
    assert data["steps"][1]["tool_name"] == "browser.search"


def test_api_browser_plan_google_search_endpoint(api_client):
    """3. POST /web/browser/plan creates Google search plan."""
    response = api_client.post(
        "/web/browser/plan?goal=Google%20kholo%20aur%20AI%20search%20karo&execute=false",
        headers={"X-API-Key": "test-key"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "PLANNING"
    assert len(data["steps"]) == 3
    assert data["steps"][1]["tool_name"] == "browser.search"
