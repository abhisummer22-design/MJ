"""Integration Test Suite for Phase 2.13 Advanced Verification.

Tests integration across:
- Tool -> VerificationRegistry -> Strategy -> Observer -> VerificationResult
- AgentController -> ToolRegistry -> Tool Execution -> VerificationEngine
- PermissionEngine -> ActionOrchestrator -> VerificationEngine -> TaskState
"""

from pathlib import Path

import pytest

from mj.agent.controller import AgentController
from mj.agent.models import AgentResult, AgentStatus
from mj.domain.enums import TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.persistence.database import init_database
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.tools.registry import get_default_tool_registry
from mj.verification.engine import VerificationEngine
from mj.verification.models import EvaluationOutcome
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry


@pytest.mark.asyncio
async def test_tool_to_verification_registry_pipeline(tmp_path: Path):
    """Real Tool execution flows into VerificationRegistry and SystemObserver."""
    reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    src = tmp_path / "integration_verif_src.txt"
    src.write_text("Hello Verification", encoding="utf-8")
    dst = tmp_path / "integration_verif_dst.txt"
    
    file_tool = reg.get("system.file_operations")
    assert file_tool is not None
    
    ctx = ExecutionContext(request_id="int_req_1", session_id="int_sess_1")
    tool_raw = await file_tool.execute(ctx, {"operation": "rename", "source": str(src), "destination": str(dst)})
    
    tool_call = ToolCall(
        call_id="call_int_1",
        tool_name="system.file_operations",
        arguments={"operation": "rename", "source": str(src), "destination": str(dst)},
    )
    tool_result = ToolResult(
        call_id="call_int_1",
        tool_name="system.file_operations",
        status=ToolStatus.SUCCESS,
        success=True,
        data=tool_raw,
    )
    
    strategy = v_reg.get_strategy_for_tool(tool_call.tool_name)
    verif = await strategy.verify(tool_call, tool_result, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.verified is True
    assert verif.actual_state["dst_exists"] is True
    assert not src.exists()
    assert dst.exists()


@pytest.mark.asyncio
async def test_agent_controller_full_verification_pipeline(tmp_path: Path):
    """AgentController user request executes tool and completes with verified status."""
    await init_database()
    controller = AgentController()
    
    src = tmp_path / "controller_src.txt"
    src.write_text("Source Data", encoding="utf-8")
    dst = tmp_path / "controller_dst.txt"
    
    prompt = f"rename file {src} to {dst}"
    
    result: AgentResult = await controller.handle_user_request(prompt, session_id="test_sess_verif_controller_1")
    
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True
    assert not src.exists()
    assert dst.exists()


@pytest.mark.asyncio
async def test_permission_orchestrator_verification_pipeline(tmp_path: Path):
    """PermissionEngine -> ActionOrchestrator -> VerificationEngine full step verification."""
    perm_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(permission_engine=perm_engine)
    verif_engine = VerificationEngine()
    
    target_file = tmp_path / "pipeline_file.txt"
    target_file.write_text("Hello World", encoding="utf-8")
    renamed_file = tmp_path / "pipeline_renamed.txt"
    
    step = TaskStep(
        step_id="step_pipe_1",
        task_id="task_pipe_1",
        sequence=0,
        description="Rename file in pipeline",
        tool_call=ToolCall(
            call_id="call_pipe_1",
            tool_name="system.file_operations",
            arguments={"operation": "rename", "source": str(target_file), "destination": str(renamed_file)},
            task_id="task_pipe_1",
            step_id="step_pipe_1",
        ),
    )
    
    perm_input = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(renamed_file),
        action_arguments=step.tool_call.arguments,
        task_id="task_pipe_1",
    )
    perm_decision = perm_engine.evaluate(perm_input)
    assert perm_decision.decision == PermissionDecisionType.ALLOW
    
    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="task_pipe_1", step_id="step_pipe_1")
    exec_res = await orchestrator.execute_step(step, perm_decision, ctx)
    assert exec_res.success is True
    
    evaluated = await verif_engine.verify_step(step)
    assert evaluated.outcome == EvaluationOutcome.SUCCESS
    assert evaluated.verified is True
    assert step.status == TaskStepStatus.COMPLETED
    assert not target_file.exists()
    assert renamed_file.exists()
