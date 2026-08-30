"""Golden multi-step visual planning test for YouTube playback workflow (Phase 2.18)."""

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.tools.web.browser.goal_planner import BrowserGoalPlanner
from mj.tools.web.browser.planner_models import PlanStatus
from mj.tools.web.browser.session import BrowserSessionManager


@pytest.mark.asyncio
async def test_youtube_golden_visual_planning_workflow():
    """Execute complete multi-step YouTube search & playback goal plan on live browser."""
    manager = BrowserSessionManager()
    registry = get_default_tool_registry()
    planner = BrowserGoalPlanner(session_manager=manager, registry=registry)
    session_id = "yt_golden_plan_sess"

    try:
        plan = planner.create_plan("YouTube par Arijit Singh ka latest song chalao", session_id=session_id)
        assert len(plan.steps) == 4

        ctx = ExecutionContext(request_id="yt_golden_req", session_id=session_id)
        # Execute plan
        executed = await planner.execute_plan(plan, ctx, dry_run=False)

        assert executed.status == PlanStatus.COMPLETED
        assert len(executed.steps) == 4
        assert executed.steps[0].verification_passed is True
        assert executed.steps[1].verification_passed is True

    finally:
        await manager.close_all()
