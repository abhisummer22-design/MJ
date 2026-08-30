"""End-to-End production-wiring test for Self-Healing & Autonomous Recovery (Phase 2.14)."""

import asyncio
from typing import Any

import pytest
from pydantic import BaseModel

from mj.agent.controller import AgentController
from mj.agent.models import AgentStatus
from mj.domain.common import DomainError
from mj.domain.enums import RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import (
    ActionOrchestrator,
    ExecutionContext,
    ToolDispatcher,
    register_execution_listener,
    unregister_execution_listener,
)
from mj.recovery import (
    FailureClass,
    RecoveryEngine,
    RecoveryStatus,
    RecoveryStrategy,
    SelfHealingEngine,
)
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
    SideEffectType,
    ToolPolicy,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.verification.engine import VerificationEngine
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver


class E2EQueryArgs(BaseModel):
    scope: str = "cpu"


class E2EFlakySystemQueryTool(BaseTool):
    """Real tool simulation in production E2E pipeline."""

    name = "e2e.system_query"
    description = "E2E query tool"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = E2EQueryArgs

    def __init__(self) -> None:
        self.call_count = 0

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.call_count += 1
        if self.call_count == 1:
            raise TimeoutError("Temporary system query timeout")
        return {"system_status": "healthy", "query_count": self.call_count}


@pytest.mark.asyncio
async def test_production_wiring_e2e_self_healing():
    """Verify REAL TOOL -> REAL FAILURE -> REAL SELF-HEALING ENGINE -> REAL STRATEGY -> REAL PERMISSION -> REAL RECOVERY -> REAL OBSERVER -> REAL VERIFICATION -> REAL TASK UPDATE."""
    e2e_tool = E2EFlakySystemQueryTool()
    registry = ToolRegistry()
    registry.register(e2e_tool)

    DEFAULT_TOOL_POLICIES["e2e.system_query"] = ToolPolicy(
        tool_name="e2e.system_query",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="E2E query tool policy",
    )

    permission_engine = PermissionEngine()
    dispatcher = ToolDispatcher(registry=registry)
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=permission_engine, registry=registry)
    observer = SystemObserver()
    evaluator = ResultEvaluator()
    verification_engine = VerificationEngine(observer=observer, evaluator=evaluator)
    recovery_engine = RecoveryEngine(registry=registry)

    # 1. Construct Real Tool Call and Task Step
    tool_call = ToolCall(
        call_id="call_e2e_01",
        tool_name="e2e.system_query",
        arguments={"scope": "cpu"},
        task_id="task_e2e_01",
        step_id="step_e2e_01",
    )
    step = TaskStep(
        step_id="step_e2e_01",
        task_id="task_e2e_01",
        sequence=0,
        description="Run E2E system query",
        tool_call=tool_call,
    )
    task = Task(
        task_id="task_e2e_01",
        user_request="check system status with self healing",
        steps=[step],
    )
    exec_ctx = ExecutionContext(task_id="task_e2e_01", step_id="step_e2e_01")

    # 2. Initial Execution Fails with Timeout
    perm_input = PermissionEvaluationInput(
        tool_name="e2e.system_query",
        target="system",
        action_arguments={"scope": "cpu"},
        task_id="task_e2e_01",
        step_id="step_e2e_01",
    )
    perm_dec = permission_engine.evaluate(perm_input)

    tool_res = await orchestrator.execute_step(step, perm_dec, context=exec_ctx)
    assert tool_res.status in {ToolStatus.FAILED, ToolStatus.TIMEOUT}
    assert step.status == TaskStepStatus.FAILED

    # 3. Post-execution verification returns FAILED
    initial_verif = await verification_engine.verify_step(step)
    assert initial_verif.outcome == EvaluationOutcome.FAILED

    # 4. Trigger Self-Healing Engine
    recovered_eval = await recovery_engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=permission_engine,
        verification_engine=verification_engine,
        context=exec_ctx,
        max_attempts=3,
    )

    # 5. Verify Recovery Succeeded & Step Completed
    assert recovered_eval.outcome == EvaluationOutcome.SUCCESS
    assert step.status == TaskStepStatus.COMPLETED
    assert step.tool_result.status == ToolStatus.SUCCESS
    assert e2e_tool.call_count == 2
