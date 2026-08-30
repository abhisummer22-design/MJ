"""Comprehensive unit, integration, and security tests for Action Orchestration (Phase 1 / Step 1.12)."""

import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel

from mj.domain.enums import RiskLevel, ToolStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall
from mj.execution import (
    ActionOrchestrator,
    ExecutionContext,
    ToolArgumentInvalidError,
    ToolDispatcher,
    ToolTimeoutError,
    register_execution_listener,
    unregister_execution_listener,
)
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    SideEffectType,
)
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry
from mj.tools.system.create_folder import CreateFolderTool
from mj.tools.system.open_app import OpenApplicationTool
from mj.tools.system.system_info import GetSystemInfoTool


class EmptyMockArgs(BaseModel):
    """Empty schema for mock tools."""


class SlowMockTool(BaseTool):
    """Tool that sleeps longer than timeout to test bounded timeout handling."""

    name = "mock.slow_tool"
    description = "A deliberately slow mock tool"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyMockArgs
    default_timeout_seconds = 0.1

    async def execute(self, context: ExecutionContext, arguments: dict, dry_run: bool = False):
        await asyncio.sleep(0.5)
        return {"done": True}


@pytest.fixture
def registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(OpenApplicationTool())
    reg.register(CreateFolderTool())
    reg.register(GetSystemInfoTool())
    reg.register(SlowMockTool())
    return reg


@pytest.fixture
def dispatcher(registry: ToolRegistry) -> ToolDispatcher:
    return ToolDispatcher(registry=registry)


@pytest.fixture
def orchestrator(registry: ToolRegistry, dispatcher: ToolDispatcher) -> ActionOrchestrator:
    return ActionOrchestrator(registry=registry, dispatcher=dispatcher)


@pytest.fixture
def allow_permission() -> PermissionDecision:
    return PermissionDecision(
        decision=PermissionDecisionType.ALLOW,
        risk_level=RiskLevel.LOW,
        requires_confirmation=False,
        policy_id="test_allow_policy",
        reason="Action authorized for testing",
    )


@pytest.fixture
def denied_permission() -> PermissionDecision:
    return PermissionDecision(
        decision=PermissionDecisionType.DENY,
        risk_level=RiskLevel.HIGH,
        requires_confirmation=False,
        policy_id="test_deny_policy",
        reason="Action denied by policy",
    )


@pytest.fixture
def confirmation_required_permission() -> PermissionDecision:
    return PermissionDecision(
        decision=PermissionDecisionType.REQUIRE_CONFIRMATION,
        risk_level=RiskLevel.HIGH,
        requires_confirmation=True,
        policy_id="high_risk_policy",
        reason="High risk confirmation required",
    )


# ==========================================
# 1. ActionOrchestrator Core Execution
# ==========================================


@pytest.mark.asyncio
async def test_orchestrator_successful_execution(
    orchestrator: ActionOrchestrator,
    allow_permission: PermissionDecision,
):
    """Orchestrator executes step, marks running, records result, sets verification_status=PENDING."""
    events_recorded = []

    async def listener(evt):
        events_recorded.append(evt)

    register_execution_listener(listener)
    try:
        call = ToolCall(
            call_id="call_sys_info_1",
            tool_name="system.get_system_info",
            arguments={"include_hardware": True},
            task_id="task_1",
            step_id="step_1",
        )
        step = TaskStep(
            step_id="step_1",
            task_id="task_1",
            sequence=0,
            description="Fetch system info",
            tool_call=call,
        )

        result = await orchestrator.execute_step(
            step=step,
            permission_decision=allow_permission,
        )

        assert result.status == ToolStatus.SUCCESS
        assert result.success is True
        assert result.data["os"] != ""
        assert result.verification_status == VerificationStatus.PENDING  # Step 1.13 handoff
        assert result.duration_ms is not None
        assert step.tool_result == result

        # Verify progress events
        assert any(e["type"] == "TOOL_STARTED" for e in events_recorded)
        assert any(e["type"] == "TOOL_RESULT" for e in events_recorded)
    finally:
        unregister_execution_listener(listener)


@pytest.mark.asyncio
async def test_orchestrator_blocks_unauthorized_action(
    orchestrator: ActionOrchestrator,
    denied_permission: PermissionDecision,
):
    """Orchestrator returns DENIED and does NOT execute tool when permission is not ALLOW."""
    call = ToolCall(
        call_id="call_sys_1",
        tool_name="system.open_application",
        arguments={"application": "Notepad"},
        task_id="task_1",
        step_id="step_1",
    )
    step = TaskStep(
        step_id="step_1",
        task_id="task_1",
        sequence=0,
        description="Launch Notepad",
        tool_call=call,
    )

    result = await orchestrator.execute_step(
        step=step,
        permission_decision=denied_permission,
    )

    assert result.status == ToolStatus.DENIED
    assert result.success is False
    assert "Permission rejected" in result.error.message


@pytest.mark.asyncio
async def test_orchestrator_blocks_confirmation_required(
    orchestrator: ActionOrchestrator,
    confirmation_required_permission: PermissionDecision,
):
    """Orchestrator blocks execution when confirmation is required."""
    call = ToolCall(
        call_id="call_sys_2",
        tool_name="system.open_application",
        arguments={"application": "Notepad"},
        task_id="task_1",
        step_id="step_1",
    )
    step = TaskStep(
        step_id="step_1",
        task_id="task_1",
        sequence=0,
        description="Launch Notepad",
        tool_call=call,
    )

    result = await orchestrator.execute_step(
        step=step,
        permission_decision=confirmation_required_permission,
    )

    assert result.status == ToolStatus.DENIED
    assert result.success is False


@pytest.mark.asyncio
async def test_orchestrator_unknown_tool_fails(
    orchestrator: ActionOrchestrator,
    allow_permission: PermissionDecision,
):
    """Unknown tool name returns TOOL_NOT_FOUND failure."""
    call = ToolCall(
        call_id="call_unknown",
        tool_name="unregistered_tool_xyz",
        arguments={},
        task_id="task_1",
        step_id="step_1",
    )
    step = TaskStep(
        step_id="step_1",
        task_id="task_1",
        sequence=0,
        description="Run unknown",
        tool_call=call,
    )

    result = await orchestrator.execute_step(
        step=step,
        permission_decision=allow_permission,
    )

    assert result.status == ToolStatus.FAILED
    assert result.error.code == "TOOL_NOT_FOUND"


# ==========================================
# 2. ToolDispatcher & Error Handling
# ==========================================


@pytest.mark.asyncio
async def test_dispatcher_timeout(dispatcher: ToolDispatcher):
    """Tool exceeding timeout threshold results in ToolTimeoutError."""
    call = ToolCall(
        call_id="call_slow",
        tool_name="mock.slow_tool",
        arguments={},
    )
    ctx = ExecutionContext()

    with pytest.raises(ToolTimeoutError):
        await dispatcher.dispatch(call, ctx, timeout_override=0.1)


@pytest.mark.asyncio
async def test_dispatcher_argument_validation(dispatcher: ToolDispatcher):
    """Invalid arguments for tool raise ToolArgumentInvalidError."""
    call = ToolCall(
        call_id="call_bad_args",
        tool_name="system.open_application",
        arguments={"application": ""},  # empty violates min_length=1
    )
    ctx = ExecutionContext()

    with pytest.raises(ToolArgumentInvalidError):
        await dispatcher.dispatch(call, ctx)


# ==========================================
# 3. Safe Concrete Tools
# ==========================================


@pytest.mark.asyncio
async def test_open_application_dry_run(registry: ToolRegistry):
    """OpenApplicationTool dry_run resolves application without launching."""
    tool = registry.get("system.open_application")
    assert tool is not None

    ctx = ExecutionContext()
    res = await tool.execute(ctx, {"application": "Notepad"}, dry_run=True)

    assert res["dry_run"] is True
    assert res["resolved_executable"] == "notepad.exe"
    assert res["status"] == "ready_to_launch"


@pytest.mark.asyncio
async def test_open_application_command_injection_rejected(registry: ToolRegistry):
    """OpenApplicationTool rejects commands with operators or path separators."""
    tool = registry.get("system.open_application")
    assert tool is not None

    ctx = ExecutionContext()
    injection_attempts = [
        "notepad & calc",
        "notepad; rm -rf",
        "../../cmd.exe",
        "notepad | calc",
    ]

    for attempt in injection_attempts:
        with pytest.raises(ToolArgumentInvalidError):
            await tool.execute(ctx, {"application": attempt})


@pytest.mark.asyncio
async def test_create_folder_tool(tmp_path: Path):
    """CreateFolderTool safely creates directory and validates traversal."""
    tool = CreateFolderTool()
    ctx = ExecutionContext()

    # 1. Safe relative creation inside tmp_path
    res = await tool.execute(ctx, {"path": str(tmp_path), "name": "MJ_Test_Dir"})
    assert res["created"] is True
    assert (tmp_path / "MJ_Test_Dir").is_dir()

    # 2. Traversal attempt rejected
    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"path": str(tmp_path), "name": "../sneaky_dir"})

    # 3. Illegal character rejected
    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"path": str(tmp_path), "name": "bad:name*"})


@pytest.mark.asyncio
async def test_get_system_info_tool():
    """GetSystemInfoTool returns clean system metrics without secrets."""
    tool = GetSystemInfoTool()
    ctx = ExecutionContext()

    res = await tool.execute(ctx, {})

    assert "os" in res
    assert "cpu_cores" in res
    assert "python_version" in res
    assert res["status"] == "online"


# ==========================================
# 4. Security & Concurrency Invariants
# ==========================================


@pytest.mark.asyncio
async def test_arbitrary_shell_and_python_blocked(
    orchestrator: ActionOrchestrator,
    allow_permission: PermissionDecision,
):
    """Attempts to invoke arbitrary shell/python as a tool name fail safely."""
    prohibited_tools = ["powershell", "cmd", "python", "sh", "bash", "eval"]

    for t in prohibited_tools:
        call = ToolCall(
            call_id=f"call_{t}",
            tool_name=t,
            arguments={"cmd": "dir"},
            task_id="task_1",
            step_id="step_1",
        )
        step = TaskStep(
            step_id="step_1",
            task_id="task_1",
            sequence=0,
            description="Attempt arbitrary shell",
            tool_call=call,
        )

        res = await orchestrator.execute_step(step, allow_permission)
        assert res.status == ToolStatus.FAILED
        assert res.error.code == "TOOL_NOT_FOUND"


@pytest.mark.asyncio
async def test_duplicate_concurrent_step_execution_locked(
    orchestrator: ActionOrchestrator,
    allow_permission: PermissionDecision,
):
    """Simultaneous concurrent execution of the same task step is blocked by lock."""
    call = ToolCall(
        call_id="call_slow",
        tool_name="mock.slow_tool",
        arguments={},
        task_id="task_locked",
        step_id="step_locked",
    )
    step = TaskStep(
        step_id="step_locked",
        task_id="task_locked",
        sequence=0,
        description="Slow step",
        tool_call=call,
    )

    # Launch step 1 and step 2 concurrently
    res1, res2 = await asyncio.gather(
        orchestrator.execute_step(step, allow_permission, timeout_override=2.0),
        orchestrator.execute_step(step, allow_permission, timeout_override=2.0),
    )

    # One succeeds, other is denied due to DUPLICATE_EXECUTION lock
    statuses = {res1.status, res2.status}
    assert ToolStatus.SUCCESS in statuses
    assert ToolStatus.DENIED in statuses
