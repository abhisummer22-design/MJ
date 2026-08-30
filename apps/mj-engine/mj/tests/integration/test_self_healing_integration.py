"""Integration tests verifying full architectural wiring of Self-Healing & Autonomous Recovery (Phase 2.14)."""

from typing import Any

import pytest
from pydantic import BaseModel

from mj.agent.controller import AgentController
from mj.agent.loop import AgentLoop
from mj.agent.models import AgentState, AgentStatus
from mj.agent.policy import AgentPolicyConfig
from mj.domain.common import DomainError, utc_now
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
    RecoveryGuard,
    RecoveryPolicyTable,
    RecoveryStatus,
    RecoveryStrategy,
    SelfHealingEngine,
)
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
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


class EmptyArgs(BaseModel):
    pass


class IntegrationFlakyTool(BaseTool):
    """Tool that fails with transient network error on attempt 1, then succeeds on attempt 2."""

    name = "integration.flaky_service"
    description = "Integration flaky service"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs

    def __init__(self) -> None:
        self.call_count = 0

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.call_count += 1
        if self.call_count == 1:
            raise TimeoutError("Initial connection timeout")
        return {"status": "success", "attempts": self.call_count}


@pytest.fixture
def integration_registry() -> ToolRegistry:
    DEFAULT_TOOL_POLICIES["integration.flaky_service"] = ToolPolicy(
        tool_name="integration.flaky_service",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Integration flaky service policy",
    )
    reg = ToolRegistry()
    reg.register(IntegrationFlakyTool())
    return reg


@pytest.mark.asyncio
async def test_full_pipeline_self_healing_agent_loop(integration_registry: ToolRegistry):
    """Verify AgentLoop -> ActionOrchestrator -> Tool -> Failure -> SelfHealingEngine -> Verification -> Task Completion."""
    flaky_tool = IntegrationFlakyTool()
    integration_registry.register(flaky_tool)

    dispatcher = ToolDispatcher(registry=integration_registry)
    permission_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(
        dispatcher=dispatcher, permission_engine=permission_engine, registry=integration_registry
    )
    observer = SystemObserver()
    evaluator = ResultEvaluator()
    verification_engine = VerificationEngine(observer=observer, evaluator=evaluator)
    recovery_engine = RecoveryEngine(registry=integration_registry)

    agent_loop = AgentLoop(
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
        call = ToolCall(
            call_id="call_flaky_integ",
            tool_name="integration.flaky_service",
            arguments={},
            task_id="task_integ",
            step_id="step_integ",
        )
        step = TaskStep(
            step_id="step_integ",
            task_id="task_integ",
            sequence=0,
            description="Execute flaky service",
            tool_call=call,
        )
        task = Task(
            task_id="task_integ",
            user_request="run flaky integration test",
            steps=[step],
        )
        state = AgentState(
            agent_run_id="run_integ_01",
            request_id="req_integ_01",
            session_id="session_integ",
            user_request="run flaky integration test",
        )
        exec_ctx = ExecutionContext(task_id="task_integ", step_id="step_integ")

        # Run end-to-end task loop
        result = await agent_loop.run_task(task, state, exec_ctx)

        # 1. Verify Task Status is COMPLETED
        assert result.status == AgentStatus.COMPLETED
        assert result.verified is True
        assert step.status == TaskStepStatus.COMPLETED
        assert step.tool_result.status == ToolStatus.SUCCESS

        # 2. Verify exactly 2 calls occurred (1 failure + 1 recovery retry)
        assert flaky_tool.call_count == 2

        # 3. Verify event stream transitions:
        # AGENT_STEP_STARTED -> TOOL_STARTED -> TOOL_FAILED -> VERIFYING -> AGENT_RECOVERY_STARTED -> RECOVERY_ATTEMPT -> RECOVERY_SUCCEEDED -> AGENT_STEP_COMPLETED -> AGENT_COMPLETED
        event_types = [e.get("type") for e in events_captured]
        assert "AGENT_STEP_STARTED" in event_types
        assert "AGENT_RECOVERY_STARTED" in event_types
        assert "RECOVERY_ATTEMPT" in event_types
        assert "RECOVERY_SUCCEEDED" in event_types
        assert "AGENT_COMPLETED" in event_types

    finally:
        unregister_execution_listener(listener)


@pytest.mark.asyncio
async def test_self_healing_file_inspection_integration(tmp_path):
    """Verify integration of file inspection recovery for uncertain file deletion."""
    test_file = tmp_path / "uncertain.txt"
    test_file.write_text("hello world")

    reg = get_default_tool_registry()
    dispatcher = ToolDispatcher(registry=reg)
    permission_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=permission_engine, registry=reg)
    observer = SystemObserver()
    evaluator = ResultEvaluator()
    verification_engine = VerificationEngine(observer=observer, evaluator=evaluator)
    recovery_engine = RecoveryEngine(registry=reg)

    call = ToolCall(
        call_id="c_del_integ",
        tool_name="system.file_operations",
        arguments={"operation": "delete", "source": str(test_file)},
        task_id="t_del_integ",
        step_id="s_del_integ",
    )
    step = TaskStep(
        step_id="s_del_integ",
        task_id="t_del_integ",
        sequence=0,
        description="Delete file with simulated uncertainty",
        tool_call=call,
        status=TaskStepStatus.FAILED,
        tool_result=ToolResult(
            call_id="c_del_integ",
            tool_name="system.file_operations",
            status=ToolStatus.FAILED,
            success=False,
            error=DomainError(code="FILE_OPERATION_FAILED", message="Uncertain delete status"),
        ),
    )

    # Recover step when file still exists on disk
    evaluated = await recovery_engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=permission_engine,
        verification_engine=verification_engine,
    )

    # Must escalate to user rather than blindly deleting again
    assert evaluated.user_action_required is True
    assert evaluated.outcome == EvaluationOutcome.UNKNOWN
    assert test_file.exists() is True  # File preserved safely
