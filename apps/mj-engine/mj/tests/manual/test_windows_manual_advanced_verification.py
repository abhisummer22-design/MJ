"""Real Windows Manual Verification Test Suite for Phase 2.13.

Executes real OS level actions under controlled environments (%TEMP%, real Windows audio, etc.)
and validates that the Advanced Verification Engine accurately observes, compares, and verifies state.
"""

import tempfile
from pathlib import Path

import pytest

from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.verification.models import VerificationQuality
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry


@pytest.mark.asyncio
async def test_real_windows_filesystem_operations_verification():
    """Real Windows filesystem verification under %TEMP%\\MJ_Verification_Test\\."""
    base_temp = Path(tempfile.gettempdir()) / "MJ_Verification_Test"
    base_temp.mkdir(parents=True, exist_ok=True)
    
    test_src = base_temp / "manual_source.txt"
    test_dst = base_temp / "manual_renamed.txt"
    if test_dst.exists():
        test_dst.unlink()
    test_src.write_text("Windows Real Disk Content", encoding="utf-8")
    
    tool_reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    file_tool = tool_reg.get("system.file_operations")
    assert file_tool is not None
    
    ctx = ExecutionContext(request_id="req_man_1", session_id="sess_man_1")
    raw_res = await file_tool.execute(ctx, {"operation": "rename", "source": str(test_src), "destination": str(test_dst)})
    
    t_call = ToolCall(call_id="c_man_1", tool_name="system.file_operations", arguments={"operation": "rename", "source": str(test_src), "destination": str(test_dst)})
    t_res = ToolResult(call_id="c_man_1", tool_name="system.file_operations", success=True, data=raw_res)
    
    strategy = v_reg.get_strategy_for_tool("system.file_operations")
    verif = await strategy.verify(t_call, t_res, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.actual_state["src_exists"] is False
    assert verif.actual_state["dst_exists"] is True
    assert not test_src.exists()
    assert test_dst.exists()
    
    # Cleanup
    if test_dst.exists():
        test_dst.unlink()


@pytest.mark.asyncio
async def test_real_windows_volume_verification():
    """Real Windows audio endpoint verification."""
    tool_reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    vol_tool = tool_reg.get("system.volume_control")
    assert vol_tool is not None
    
    ctx = ExecutionContext(request_id="req_vol_1", session_id="sess_vol_1")
    # Read current volume
    raw_vol = await vol_tool.execute(ctx, {"action": "get"})
    
    t_call = ToolCall(call_id="c_vol_1", tool_name="system.volume_control", arguments={"action": "get"})
    t_res = ToolResult(call_id="c_vol_1", tool_name="system.volume_control", success=True, data=raw_vol)
    
    strategy = v_reg.get_strategy_for_tool("system.volume_control")
    verif = await strategy.verify(t_call, t_res, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert "volume" in verif.actual_state
    assert "muted" in verif.actual_state
    assert 0 <= verif.actual_state["volume"] <= 100


@pytest.mark.asyncio
async def test_real_windows_brightness_verification():
    """Real Windows display brightness verification (handles supported or clean unsupported)."""
    tool_reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    bright_tool = tool_reg.get("system.brightness_control")
    assert bright_tool is not None
    
    ctx = ExecutionContext(request_id="req_br_1", session_id="sess_br_1")
    raw_br = await bright_tool.execute(ctx, {"action": "get"})
    
    t_call = ToolCall(call_id="c_br_1", tool_name="system.brightness_control", arguments={"action": "get"})
    t_res = ToolResult(call_id="c_br_1", tool_name="system.brightness_control", success=True, data=raw_br)
    
    strategy = v_reg.get_strategy_for_tool("system.brightness_control")
    verif = await strategy.verify(t_call, t_res, observer)
    
    # Either verified percentage or verified as unsupported
    assert verif.status in {VerificationStatus.VERIFIED, VerificationStatus.UNSUPPORTED}
    assert verif.quality in {VerificationQuality.EXACT, VerificationQuality.STRONG, VerificationQuality.UNSUPPORTED}


@pytest.mark.asyncio
async def test_real_windows_system_overview_verification():
    """Real Windows resource metrics capture and bounds verification."""
    tool_reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()
    
    overview_tool = tool_reg.get("system.system_overview")
    assert overview_tool is not None
    
    ctx = ExecutionContext(request_id="req_ov_1", session_id="sess_ov_1")
    raw_ov = await overview_tool.execute(ctx, {})
    
    t_call = ToolCall(call_id="c_ov_1", tool_name="system.system_overview", arguments={})
    t_res = ToolResult(call_id="c_ov_1", tool_name="system.system_overview", success=True, data=raw_ov)
    
    strategy = v_reg.get_strategy_for_tool("system.system_overview")
    verif = await strategy.verify(t_call, t_res, observer)
    
    assert verif.status == VerificationStatus.VERIFIED
    assert 0.0 <= verif.actual_state["cpu_percent"] <= 100.0
    assert 0.0 <= verif.actual_state["memory_percent"] <= 100.0
    assert verif.actual_state["process_count"] >= 1
    assert verif.quality == VerificationQuality.EXACT
