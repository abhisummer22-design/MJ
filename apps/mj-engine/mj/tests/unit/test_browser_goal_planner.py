"""Unit tests for Phase 2.18 Browser Goal Planner."""

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.registry import ToolRegistry
from mj.tools.web.browser.goal_planner import BrowserGoalPlanner
from mj.tools.web.browser.planner_models import PlanStatus, StepStatus


class DummyTool:
    def __init__(self, name: str, success: bool = True, data: dict | None = None) -> None:
        self.name = name
        self.success = success
        self.data = data or {}
        self.call_count = 0
        self.last_args: dict = {}

    async def execute(self, context: ExecutionContext, arguments: dict, dry_run: bool = False) -> dict:
        self.call_count += 1
        self.last_args = arguments
        if not self.success:
            raise RuntimeError(f"Tool {self.name} simulated failure")
        return {
            "status": "COMPLETED",
            "verified": True,
            "evidence": f"{self.name} executed successfully",
            **self.data,
        }


# ==========================================
# 1. Goal Decomposition Tests
# ==========================================


def test_decompose_youtube_goal():
    """1. BrowserGoalPlanner decomposes YouTube goal into open, search, click, scroll sequence."""
    planner = BrowserGoalPlanner()
    plan = planner.create_plan("YouTube par Arijit Singh ka latest song chalao", session_id="yt_sess")

    assert plan.goal == "YouTube par Arijit Singh ka latest song chalao"
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "browser.open"
    assert plan.steps[1].tool_name == "browser.search"
    assert plan.steps[1].arguments.get("engine") == "youtube"
    assert "Arijit Singh" in plan.steps[1].arguments.get("query", "")
    assert plan.steps[2].tool_name == "browser.click"
    assert plan.steps[3].tool_name == "browser.scroll"


def test_decompose_google_search_goal():
    """2. BrowserGoalPlanner decomposes Google search goal into open, search, scroll."""
    planner = BrowserGoalPlanner()
    plan = planner.create_plan("Google kholo aur AI agents ke baare mein search karo")

    assert len(plan.steps) == 3
    assert plan.steps[0].tool_name == "browser.open"
    assert plan.steps[1].tool_name == "browser.search"
    assert plan.steps[1].arguments.get("engine") == "google"
    assert "AI agents" in plan.steps[1].arguments.get("query", "")
    assert plan.steps[2].tool_name == "browser.scroll"


def test_decompose_web_search_handoff_goal():
    """3. BrowserGoalPlanner decomposes web search and page open handoff."""
    planner = BrowserGoalPlanner()
    plan = planner.create_plan("OpenAI ka article web par dhundho aur page kholo")

    assert len(plan.steps) == 3
    assert plan.steps[0].tool_name == "web.search"
    assert plan.steps[1].tool_name == "browser.open"
    assert plan.steps[2].tool_name == "browser.navigate"


# ==========================================
# 2. Plan Execution & Step Progression Tests
# ==========================================


@pytest.mark.asyncio
async def test_execute_plan_dry_run():
    """4. Dry run marks plan and all steps completed without calling tools."""
    registry = ToolRegistry()
    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("YouTube par Arijit Singh chalao")

    ctx = ExecutionContext(request_id="dry_req", session_id="s1")
    executed = await planner.execute_plan(plan, ctx, dry_run=True)

    assert executed.status == PlanStatus.COMPLETED
    assert "[Dry-Run]" in executed.summary
    for step in executed.steps:
        assert step.status == StepStatus.VERIFIED
        assert step.verification_passed is True


@pytest.mark.asyncio
async def test_execute_plan_success_flow():
    """5. Successful step execution verifies all steps and marks plan COMPLETED."""
    registry = ToolRegistry()
    t_open = DummyTool("browser.open")
    t_search = DummyTool("browser.search")
    t_click = DummyTool("browser.click")
    t_scroll = DummyTool("browser.scroll")

    registry.register(t_open)
    registry.register(t_search)
    registry.register(t_click)
    registry.register(t_scroll)

    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("YouTube par Arijit Singh chalao", session_id="s1")

    ctx = ExecutionContext(request_id="req1", session_id="s1")
    executed = await planner.execute_plan(plan, ctx, dry_run=False)

    assert executed.status == PlanStatus.COMPLETED
    assert t_open.call_count == 1
    assert t_search.call_count == 1
    assert t_click.call_count == 1
    assert t_scroll.call_count == 1
    assert executed.steps[0].status == StepStatus.VERIFIED
    assert executed.steps[1].status == StepStatus.VERIFIED


@pytest.mark.asyncio
async def test_execute_plan_web_search_dynamic_handoff():
    """6. Web search top result URL is handed off dynamically to next browser.navigate step."""
    registry = ToolRegistry()
    t_search = DummyTool("web.search", data={"results": [{"title": "OpenAI News", "url": "https://openai.com/news"}]})
    t_open = DummyTool("browser.open")
    t_nav = DummyTool("browser.navigate")

    registry.register(t_search)
    registry.register(t_open)
    registry.register(t_nav)

    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("OpenAI ka article web par dhundho aur page kholo", session_id="s1")

    ctx = ExecutionContext(request_id="req_handoff", session_id="s1")
    executed = await planner.execute_plan(plan, ctx)

    assert executed.status == PlanStatus.COMPLETED
    assert t_nav.last_args.get("url") == "https://openai.com/news"


# ==========================================
# 3. Re-Planning & Error Handling Tests
# ==========================================


@pytest.mark.asyncio
async def test_execute_plan_unregistered_tool_fails():
    """7. Unregistered tool marks step and plan FAILED."""
    registry = ToolRegistry()  # Empty registry
    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("YouTube par song chalao")

    ctx = ExecutionContext(request_id="req_unreg", session_id="s1")
    executed = await planner.execute_plan(plan, ctx)

    assert executed.status == PlanStatus.FAILED
    assert "not registered" in executed.error


@pytest.mark.asyncio
async def test_execute_plan_exhausts_replans_on_persistent_failure():
    """8. Persistent step failure exhausts max_replans budget and fails gracefully."""
    registry = ToolRegistry()
    t_open = DummyTool("browser.open", success=False)
    registry.register(t_open)

    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("Google kholo", session_id="s1")
    plan.max_replans = 2

    ctx = ExecutionContext(request_id="req_replan", session_id="s1")
    executed = await planner.execute_plan(plan, ctx)

    assert executed.status == PlanStatus.FAILED
    assert executed.replans_count == 2
    assert "Plan failed at step" in executed.error


# ==========================================
# 4. Loop Detection Tests
# ==========================================


@pytest.mark.asyncio
async def test_loop_detection_aborts_on_repeating_action():
    """9. Executing the same identical action signature 3 times triggers LOOP_DETECTED."""
    registry = ToolRegistry()
    t_open = DummyTool("browser.open")
    registry.register(t_open)

    planner = BrowserGoalPlanner(registry=registry)
    plan = planner.create_plan("Open", session_id="s1")
    # Manually add repeating identical steps to test loop detector
    plan.steps = [
        plan.steps[0],
        plan.steps[0],
        plan.steps[0],
        plan.steps[0],
    ]

    ctx = ExecutionContext(request_id="req_loop", session_id="s1")
    executed = await planner.execute_plan(plan, ctx)

    assert executed.status == PlanStatus.LOOP_DETECTED
    assert "Plan loop detected" in executed.error
