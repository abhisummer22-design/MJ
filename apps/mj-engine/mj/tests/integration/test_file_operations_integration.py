"""Integration tests for Phase 2.12 Controlled File Operations wiring and confirmation engine."""

from pathlib import Path

import pytest

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.evaluator import PermissionEngine
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.file_operations import DeleteFileTool


@pytest.mark.asyncio
async def test_agent_controller_file_operation_execution_pipeline(tmp_path: Path):
    """Verify full pipeline: Controller -> ToolRegistry -> FileOperationsTool -> Real Disk -> Result."""
    src = tmp_path / "report_pipeline.txt"
    src.write_text("Pipeline Content", encoding="utf-8")
    dst = tmp_path / "report_renamed.txt"
    reg = get_default_tool_registry()
    tool = reg.get("system.file_operations")


    assert tool is not None

    ctx = ExecutionContext(request_id="req_pipe_1", session_id="sess_1", task_id="task_1")
    res = await tool.execute(ctx, {"operation": "rename", "source": str(src), "destination": str(dst)})

    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert not src.exists()
    assert dst.exists()


@pytest.mark.asyncio
async def test_delete_file_high_risk_and_confirmation_requirement(tmp_path: Path):
    """Verify delete operation is identified as HIGH risk and enforces confirmation flow."""
    target_file = tmp_path / "sensitive_to_delete.txt"
    target_file.write_text("Delete Me", encoding="utf-8")

    from mj.security.models import PermissionDecisionType, PermissionEvaluationInput

    perm_engine = PermissionEngine()
    input_data = PermissionEvaluationInput(
        tool_name="system.delete_file",
        target=str(target_file),
    )
    decision = perm_engine.evaluate(input_data)

    assert decision.risk_level == RiskLevel.HIGH
    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION

    # Test dynamic delete risk on system.file_operations
    dyn_input = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="delete sensitive_to_delete.txt",
    )
    dyn_decision = perm_engine.evaluate(dyn_input)
    assert dyn_decision.risk_level == RiskLevel.HIGH
    assert dyn_decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION

    # Now execute delete once confirmed
    ctx = ExecutionContext(request_id="req_del_1", session_id="sess_1", task_id="task_del_1")
    del_tool = DeleteFileTool()
    del_res = await del_tool.execute(ctx, {"source": str(target_file)})

    assert del_res["operation"] == "delete"
    assert not target_file.exists()

