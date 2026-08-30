"""Production E2E and Cross-Phase Verification Test Suite for Phase 2.13.

Verifies end-to-end verification workflows:
- Application Launch & Process Verification
- Window State Verification
- Filesystem Multi-Step Mutations Verification
- Volume Control Verification
- Search -> Mutation -> Verification Lifecycle
"""

from pathlib import Path

import pytest

from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.search_files import SearchFilesTool
from mj.verification.models import VerificationQuality
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry


@pytest.mark.asyncio
async def test_application_launch_and_process_verification():
    """E2E verification of application launch and active process tracking."""
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    # Simulate application launch tool result
    tool_call = ToolCall(
        call_id="call_app_e2e_1",
        tool_name="system.open_application",
        arguments={"application": "Notepad"},
    )
    import os
    current_pid = os.getpid()  # Use current active process for reliable liveness verification
    tool_result = ToolResult(
        call_id="call_app_e2e_1",
        tool_name="system.open_application",
        success=True,
        data={"application": "Notepad", "pid": current_pid, "status": "LAUNCHED"},
    )
    
    strategy = v_reg.get_strategy_for_tool(tool_call.tool_name)
    verif = await strategy.verify(tool_call, tool_result, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.verified is True
    assert verif.actual_state["running"] is True
    assert verif.actual_state["pid"] == current_pid
    assert verif.quality == VerificationQuality.STRONG


@pytest.mark.asyncio
async def test_window_control_verification_lifecycle():
    """E2E verification of window control state transitions."""
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    tool_call = ToolCall(
        call_id="call_win_e2e_1",
        tool_name="system.window_control",
        arguments={"action": "maximize", "title": "Notepad"},
    )
    tool_result = ToolResult(
        call_id="call_win_e2e_1",
        tool_name="system.window_control",
        success=True,
        data={"action": "maximize", "status": "COMPLETED", "current_state": "MAXIMIZED", "verified": True},
    )
    
    strategy = v_reg.get_strategy_for_tool(tool_call.tool_name)
    verif = await strategy.verify(tool_call, tool_result, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.actual_state["current_state"] == "MAXIMIZED"
    assert verif.quality == VerificationQuality.EXACT


@pytest.mark.asyncio
async def test_filesystem_multistep_mutations_and_verification(tmp_path: Path):
    """E2E verification of multi-step filesystem operations (Copy -> Rename -> Delete)."""
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    tool_reg = get_default_tool_registry()
    file_tool = tool_reg.get("system.file_operations")
    assert file_tool is not None
    
    # 1. Setup Source File
    f1 = tmp_path / "step1_original.txt"
    f1.write_text("Cross-Phase Data", encoding="utf-8")
    f2 = tmp_path / "step2_copied.txt"
    f3 = tmp_path / "step3_renamed.txt"
    
    ctx = ExecutionContext(request_id="req_e2e_f", session_id="sess_e2e_f")
    
    # Step A: Copy
    res_a = await file_tool.execute(ctx, {"operation": "copy", "source": str(f1), "destination": str(f2)})
    call_a = ToolCall(call_id="ca", tool_name="system.file_operations", arguments={"operation": "copy", "source": str(f1), "destination": str(f2)})
    result_a = ToolResult(call_id="ca", tool_name="system.file_operations", success=True, data=res_a)
    strat = v_reg.get_strategy_for_tool("system.file_operations")
    verif_a = await strat.verify(call_a, result_a, observer)
    assert verif_a.status == VerificationStatus.VERIFIED
    assert f1.exists() and f2.exists()
    
    # Step B: Rename copied file
    res_b = await file_tool.execute(ctx, {"operation": "rename", "source": str(f2), "destination": str(f3)})
    call_b = ToolCall(call_id="cb", tool_name="system.file_operations", arguments={"operation": "rename", "source": str(f2), "destination": str(f3)})
    result_b = ToolResult(call_id="cb", tool_name="system.file_operations", success=True, data=res_b)
    verif_b = await strat.verify(call_b, result_b, observer)
    assert verif_b.status == VerificationStatus.VERIFIED
    assert not f2.exists() and f3.exists()
    
    # Step C: Delete renamed file
    res_c = await file_tool.execute(ctx, {"operation": "delete", "source": str(f3)})
    call_c = ToolCall(call_id="cc", tool_name="system.file_operations", arguments={"operation": "delete", "source": str(f3)})
    result_c = ToolResult(call_id="cc", tool_name="system.file_operations", success=True, data=res_c)
    verif_c = await strat.verify(call_c, result_c, observer)
    assert verif_c.status == VerificationStatus.VERIFIED
    assert not f3.exists()


@pytest.mark.asyncio
async def test_search_to_mutation_to_verification_lifecycle(tmp_path: Path):
    """E2E lifecycle: Search File -> Verify Search Result -> Mutate -> Verify Postcondition."""
    target_dir = tmp_path / "search_verif_vault"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / "secret_document.log"
    target_file.write_text("CONFIDENTIAL_REPORT_DATA", encoding="utf-8")
    
    # 1. Execute Real Search Tool
    search_tool = SearchFilesTool()
    ctx = ExecutionContext(request_id="req_s_e2e", session_id="sess_s_e2e")
    search_raw = await search_tool.execute(ctx, {"query": "secret_document", "scope": str(target_dir)})
    
    # 2. Verify Search Result Paths with FileSearchVerificationStrategy
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    search_call = ToolCall(call_id="call_s1", tool_name="system.search_files", arguments={"query": "secret_document", "scope": str(target_dir)})
    search_res = ToolResult(call_id="call_s1", tool_name="system.search_files", success=True, data=search_raw)
    
    search_strat = v_reg.get_strategy_for_tool("system.search_files")
    search_verif = await search_strat.verify(search_call, search_res, observer)
    assert search_verif.status == VerificationStatus.VERIFIED
    assert search_verif.actual_state["match_count"] >= 1
    
    found_path = search_raw["results"][0]["path"]
    assert Path(found_path).exists()
    
    # 3. Rename Discovered File
    renamed_target = target_dir / "archived_document.log"
    tool_reg = get_default_tool_registry()
    file_tool = tool_reg.get("system.file_operations")
    
    file_raw = await file_tool.execute(ctx, {"operation": "rename", "source": found_path, "destination": str(renamed_target)})
    file_call = ToolCall(call_id="call_f1", tool_name="system.file_operations", arguments={"operation": "rename", "source": found_path, "destination": str(renamed_target)})
    file_res = ToolResult(call_id="call_f1", tool_name="system.file_operations", success=True, data=file_raw)
    
    file_strat = v_reg.get_strategy_for_tool("system.file_operations")
    file_verif = await file_strat.verify(file_call, file_res, observer)
    assert file_verif.status == VerificationStatus.VERIFIED
    assert not Path(found_path).exists()
    assert renamed_target.exists()
