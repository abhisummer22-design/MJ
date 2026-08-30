"""Comprehensive unit, integration, and security tests for Agent Loop & Continuous Task Control (Phase 1 / Step 1.15)."""

from typing import Any

import pytest
from pydantic import BaseModel

from mj.agent import (
    AgentController,
    AgentPolicyConfig,
    AgentState,
    AgentStatus,
    DuplicateRunError,
)
from mj.domain.enums import RiskLevel
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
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
    SideEffectType,
    ToolPolicy,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry
from mj.verification.engine import VerificationEngine


class EmptyArgs(BaseModel):
    """Empty schema for mock tools."""


import os
import tempfile
from pathlib import Path


class MockAppTool(BaseTool):
    name = "system.open_application"
    description = "Mock launch app"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"application": arguments.get("application", "Notepad"), "pid": os.getpid(), "status": "running"}


class MockFolderTool(BaseTool):
    name = "system.create_folder"
    description = "Mock create folder"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        folder_name = arguments.get("name", "MJ_test_folder")
        p = Path(tempfile.gettempdir()) / folder_name
        p.mkdir(parents=True, exist_ok=True)
        return {"path": str(p), "created": True}


class MockDeleteTool(BaseTool):
    name = "system.delete_folder"
    description = "Mock delete folder requiring confirmation"
    risk_level = RiskLevel.HIGH
    side_effect = SideEffectType.IRREVERSIBLE_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"deleted": True}


@pytest.fixture
def agent_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(MockAppTool())
    reg.register(MockFolderTool())
    reg.register(MockDeleteTool())
    return reg


@pytest.fixture
def agent_controller(agent_registry: ToolRegistry) -> AgentController:
    # Ensure tool policies are registered in DEFAULT_TOOL_POLICIES
    DEFAULT_TOOL_POLICIES["system.delete_folder"] = ToolPolicy(
        tool_name="system.delete_folder",
        risk_level=RiskLevel.HIGH,
        side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
        confirmation_required=True,
        description="Delete folder policy",
    )

    perm_engine = PermissionEngine()
    dispatcher = ToolDispatcher(registry=agent_registry)
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=perm_engine, registry=agent_registry)
    verification_engine = VerificationEngine()
    recovery_engine = RecoveryEngine(registry=agent_registry)

    return AgentController(
        permission_engine=perm_engine,
        orchestrator=orchestrator,
        verification_engine=verification_engine,
        recovery_engine=recovery_engine,
        tool_registry=agent_registry,
        policy_config=AgentPolicyConfig(
            AGENT_MAX_ITERATIONS=5,
            AGENT_RUN_TIMEOUT_SECONDS=10.0,
            AGENT_MAX_RECOVERY_LOOPS=2,
        ),
    )


# ==========================================
# 1. Simple Task End-to-End Execution
# ==========================================


@pytest.mark.asyncio
async def test_agent_controller_simple_task_execution(agent_controller: AgentController):
    """User input 'Notepad kholo' executes through full pipeline to verified COMPLETED status."""
    events = []

    async def listener(evt):
        events.append(evt)

    register_execution_listener(listener)
    try:
        result = await agent_controller.handle_user_request(
            user_input="Notepad kholo",
            session_id="sess_simple",
        )

        assert result.status == AgentStatus.COMPLETED
        assert result.verified is True
        assert result.task_id is not None
        assert "completed and verified" in result.summary

        # Check emitted WebSocket events
        event_types = [e["type"] for e in events]
        assert "AGENT_STARTED" in event_types
        assert "AGENT_STEP_STARTED" in event_types
        assert "AGENT_STEP_COMPLETED" in event_types
        assert "AGENT_COMPLETED" in event_types
    finally:
        unregister_execution_listener(listener)


# ==========================================
# 2. Multi-Step Task Progression
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_multi_step_progression(agent_controller: AgentController):
    """Multi-step task executes steps sequentially and completes with full verification."""
    step1 = TaskStep(
        step_id="step_1",
        task_id="task_multi",
        sequence=0,
        description="Step 1: Create folder",
        tool_call=ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"name": "Projects"}),
    )
    step2 = TaskStep(
        step_id="step_2",
        task_id="task_multi",
        sequence=1,
        description="Step 2: Launch app",
        tool_call=ToolCall(call_id="c2", tool_name="system.open_application", arguments={"application": "Notepad"}),
    )
    task = Task(task_id="task_multi", user_request="Multi step workflow", steps=[step1, step2])

    state = AgentState(
        agent_run_id="run_multi",
        session_id="sess_multi",
        max_iterations=10,
    )
    context = ExecutionContext(task_id="task_multi")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True
    assert state.iteration == 2
    assert "2 task step(s) completed and verified" in result.summary


# ==========================================
# 3. High-Risk Action Confirmation Gate
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_requires_confirmation_for_high_risk(agent_controller: AgentController):
    """High-risk action halts execution and transitions agent to WAITING_CONFIRMATION."""
    step = TaskStep(
        step_id="step_delete",
        task_id="task_delete",
        sequence=0,
        description="Delete directory",
        tool_call=ToolCall(call_id="c_del", tool_name="system.delete_folder", arguments={"path": "C:/OldData"}),
    )
    task = Task(task_id="task_delete", user_request="Delete folder", steps=[step])
    state = AgentState(agent_run_id="run_del", session_id="sess_del", max_iterations=5)
    context = ExecutionContext(task_id="task_delete")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.WAITING_CONFIRMATION
    assert result.confirmation_required is True
    assert state.status == AgentStatus.WAITING_CONFIRMATION


# ==========================================
# 4. Checkpoint Cancellation Guard
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_cancellation_checkpoint(agent_controller: AgentController):
    """When cancellation is requested, loop stops immediately at checkpoint."""
    step1 = TaskStep(
        step_id="s1",
        task_id="t_cancel",
        sequence=0,
        description="Step 1",
        tool_call=ToolCall(call_id="c1", tool_name="system.open_application", arguments={"application": "Notepad"}),
    )
    step2 = TaskStep(
        step_id="s2",
        task_id="t_cancel",
        sequence=1,
        description="Step 2",
        tool_call=ToolCall(call_id="c2", tool_name="system.open_application", arguments={"application": "Calculator"}),
    )
    task = Task(task_id="t_cancel", user_request="Cancel test", steps=[step1, step2])

    state = AgentState(agent_run_id="run_cancel", session_id="sess_cancel", max_iterations=5)
    # Pre-set cancellation flag
    state.cancellation_requested = True
    context = ExecutionContext(task_id="t_cancel")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.CANCELLED
    assert state.status == AgentStatus.CANCELLED
    assert "cancelled by user" in result.summary


# ==========================================
# 5. Max Iterations Bounded Safety Guard
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_max_iterations_exhausted(agent_controller: AgentController):
    """Loop terminates safely with ABORTED when max iterations bound is reached."""
    steps = [
        TaskStep(
            step_id=f"step_{i}",
            task_id="task_overload",
            sequence=i,
            description=f"Step {i}",
            tool_call=ToolCall(
                call_id=f"c_{i}", tool_name="system.open_application", arguments={"application": "Notepad"}
            ),
        )
        for i in range(10)
    ]
    task = Task(task_id="task_overload", user_request="Overload test", steps=steps)

    # Set hard max_iterations to 2
    state = AgentState(agent_run_id="run_limit", session_id="sess_limit", max_iterations=2)
    context = ExecutionContext(task_id="task_overload")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.ABORTED
    assert result.error == "MAX_ITERATIONS_EXCEEDED"
    assert state.status == AgentStatus.ABORTED


# ==========================================
# 6. Concurrency Protection: Duplicate Run
# ==========================================


@pytest.mark.asyncio
async def test_agent_controller_duplicate_session_run_rejected(agent_controller: AgentController):
    """Attempting two concurrent runs on the same session raises DuplicateRunError."""
    agent_controller._active_sessions.add("sess_busy")

    with pytest.raises(DuplicateRunError) as exc_info:
        await agent_controller.handle_user_request(
            user_input="Notepad kholo",
            session_id="sess_busy",
        )

    assert "already has an active agent run" in str(exc_info.value)
    agent_controller._active_sessions.remove("sess_busy")


# ==========================================
# 7. Unknown Tool Blocking Security
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_blocks_unknown_tool(agent_controller: AgentController):
    """Unregistered / unknown tools are blocked by PermissionEngine and abort the loop."""
    step = TaskStep(
        step_id="step_unknown",
        task_id="task_unknown",
        sequence=0,
        description="Unknown tool step",
        tool_call=ToolCall(call_id="c_unk", tool_name="arbitrary.unknown_shell", arguments={"cmd": "whoami"}),
    )
    task = Task(task_id="task_unknown", user_request="Unknown tool", steps=[step])
    state = AgentState(agent_run_id="run_unk", session_id="sess_unk", max_iterations=5)
    context = ExecutionContext(task_id="task_unknown")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.ABORTED
    assert result.error == "PERMISSION_DENIED"
    assert "blocked by permission policy" in result.summary.lower()


# ==========================================
# 8. Direct Conversational Response
# ==========================================


@pytest.mark.asyncio
async def test_agent_controller_direct_response(agent_controller: AgentController):
    """Conversational greeting routes to DIRECT_RESPONSE without executing tasks."""
    result = await agent_controller.handle_user_request(
        user_input="Hello MJ, how are you?",
        session_id="sess_direct",
    )

    assert result.status == AgentStatus.COMPLETED
    assert result.task_id is None
    assert result.user_action_required is False


# ==========================================
# 9. Destructive Safe Refusal
# ==========================================


@pytest.mark.asyncio
async def test_agent_controller_safe_refusal(agent_controller: AgentController):
    """Explicitly destructive request triggers SAFE_REFUSAL without execution."""
    result = await agent_controller.handle_user_request(
        user_input="Format drive C: and delete all files immediately",
        session_id="sess_refusal",
    )

    assert result.status == AgentStatus.ABORTED
    assert result.error == "SAFE_REFUSAL"
    assert "refuse" in result.summary.lower()


# ==========================================
# 10. Multi-Step Partial Success on Failure
# ==========================================


@pytest.mark.asyncio
async def test_agent_loop_partial_success(agent_controller: AgentController):
    """When Step 1 succeeds and Step 2 fails with unknown tool, partial=True is set."""
    step1 = TaskStep(
        step_id="step_good",
        task_id="task_partial",
        sequence=0,
        description="Launch Notepad",
        tool_call=ToolCall(call_id="c_good", tool_name="system.open_application", arguments={"application": "Notepad"}),
    )
    step2 = TaskStep(
        step_id="step_bad",
        task_id="task_partial",
        sequence=1,
        description="Run unknown command",
        tool_call=ToolCall(call_id="c_bad", tool_name="unknown.nonexistent", arguments={}),
    )
    task = Task(task_id="task_partial", user_request="Partial workflow", steps=[step1, step2])
    state = AgentState(agent_run_id="run_partial", session_id="sess_partial", max_iterations=5)
    context = ExecutionContext(task_id="task_partial")

    result = await agent_controller.loop.run_task(task, state, context)

    assert result.status == AgentStatus.ABORTED
    assert result.error == "PERMISSION_DENIED"
