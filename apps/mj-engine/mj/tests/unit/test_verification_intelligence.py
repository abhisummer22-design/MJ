"""Comprehensive Unit and Intelligence Test Suite for Phase 2.13 Advanced Verification.

Tests all 36 core engine, filesystem, audio, display, windows, process, and system overview
verification requirements including tolerances, stale state, timeouts, and cancellation.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mj.domain.enums import VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.verification.engine import VerificationEngine
from mj.verification.errors import VerificationTimeoutError
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationQuality, VerificationResult
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import (
    BaseVerificationStrategy,
    BrightnessVerificationStrategy,
    FileOperationVerificationStrategy,
    FileSearchVerificationStrategy,
    FilesystemVerificationStrategy,
    NoVerificationStrategy,
    ProcessMonitorVerificationStrategy,
    ProcessVerificationStrategy,
    StructureValidationStrategy,
    SystemOverviewVerificationStrategy,
    VolumeVerificationStrategy,
    WindowVerificationStrategy,
)

# ==========================================
# 1. Core Engine Tests
# ==========================================

@pytest.mark.asyncio
async def test_correct_strategy_dispatch():
    """VerificationRegistry maps tool names to correct specialized strategies."""
    reg = get_default_verification_registry()
    
    assert isinstance(reg.get_strategy_for_tool("system.open_application"), ProcessVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.create_folder"), FilesystemVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.search_files"), FileSearchVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.volume_control"), VolumeVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.brightness_control"), BrightnessVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.process_monitor"), ProcessMonitorVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.system_overview"), SystemOverviewVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.window_control"), WindowVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.file_operations"), FileOperationVerificationStrategy)
    assert isinstance(reg.get_strategy_for_tool("system.get_system_info"), StructureValidationStrategy)


@pytest.mark.asyncio
async def test_unknown_strategy_fallback():
    """Unmapped tools fall back to NoVerificationStrategy with NOT_REQUIRED status."""
    reg = get_default_verification_registry()
    fallback = reg.get_strategy_for_tool("completely.unknown.tool.action")
    assert isinstance(fallback, NoVerificationStrategy)
    
    tool_call = ToolCall(call_id="c1", tool_name="unknown", arguments={})
    tool_result = ToolResult(call_id="c1", tool_name="unknown", success=True)
    res = await fallback.verify(tool_call, tool_result, SystemObserver())
    assert res.status == VerificationStatus.NOT_REQUIRED
    assert res.verified is True


@pytest.mark.asyncio
async def test_valid_expected_actual_comparison():
    """VerificationResult captures distinct expected_state and actual_state dicts."""
    strategy = VolumeVerificationStrategy()
    tool_call = ToolCall(call_id="c1", tool_name="system.volume_control", arguments={"value": 50})
    tool_result = ToolResult(call_id="c1", tool_name="system.volume_control", success=True, data={"volume": 50, "muted": False, "verified": True})
    
    res = await strategy.verify(tool_call, tool_result, SystemObserver())
    assert res.status == VerificationStatus.VERIFIED
    assert res.expected_state == {"volume": 50, "muted": False}
    assert res.actual_state == {"volume": 50, "muted": False}
    assert res.quality == VerificationQuality.EXACT
    assert res.strategy_name == "VOLUME_VERIFICATION"


@pytest.mark.asyncio
async def test_mismatch_detection():
    """Disproved outcome marks FAILED status and quality FAILED."""
    strategy = FilesystemVerificationStrategy()
    tool_call = ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"path": "C:/fake/nonexistent/dir"})
    tool_result = ToolResult(call_id="c1", tool_name="system.create_folder", success=True, data={"path": "C:/fake/nonexistent/dir"})
    
    res = await strategy.verify(tool_call, tool_result, SystemObserver())
    assert res.status == VerificationStatus.FAILED
    assert res.verified is True  # Proved failure
    assert res.quality == VerificationQuality.FAILED


@pytest.mark.asyncio
async def test_partial_verification_status():
    """ResultEvaluator normalizes PARTIAL status to PARTIAL_SUCCESS."""
    evaluator = ResultEvaluator()
    tool_result = ToolResult(call_id="c1", tool_name="tool", success=True)
    verif = VerificationResult(
        status=VerificationStatus.PARTIAL,
        verified=True,
        evidence="Process exists but window title unavailable",
        expected="Full verification",
        actual="Partial state",
        quality=VerificationQuality.PARTIAL,
    )
    evaluated = evaluator.evaluate(tool_result, verif)
    assert evaluated.outcome == EvaluationOutcome.PARTIAL_SUCCESS
    assert evaluated.user_action_required is True


@pytest.mark.asyncio
async def test_unsupported_verification_status():
    """ResultEvaluator treats UNSUPPORTED verification as SUCCESS without marking failed."""
    evaluator = ResultEvaluator()
    tool_result = ToolResult(call_id="c1", tool_name="tool", success=True)
    verif = VerificationResult(
        status=VerificationStatus.UNSUPPORTED,
        verified=True,
        evidence="Hardware does not support brightness reading",
        expected="Supported",
        actual="Unsupported",
        quality=VerificationQuality.UNSUPPORTED,
    )
    evaluated = evaluator.evaluate(tool_result, verif)
    assert evaluated.outcome == EvaluationOutcome.SUCCESS
    assert evaluated.user_action_required is False


@pytest.mark.asyncio
async def test_stale_observation_detection():
    """VerificationEngine detects results completed >30s ago as STALE."""
    engine = VerificationEngine()
    old_time = datetime.now(UTC) - timedelta(seconds=45)
    
    step = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="Old step",
        tool_call=ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"path": "test"}),
        tool_result=ToolResult(
            call_id="c1",
            tool_name="system.create_folder",
            success=True,
            completed_at=old_time,
        ),
    )
    
    evaluated = await engine.verify_step(step)
    assert evaluated.outcome == EvaluationOutcome.UNKNOWN
    assert evaluated.verification.status == VerificationStatus.STALE
    assert "stale" in evaluated.verification.evidence.lower()


@pytest.mark.asyncio
async def test_verification_timeout():
    """VerificationTimeoutError generates TIMEOUT status."""
    engine = VerificationEngine()
    
    class SlowStrategy(BaseVerificationStrategy):
        name = "SLOW"
        def supports(self, tool_name: str) -> bool:
            return tool_name == "system.slow_tool"
        async def verify(self, tool_call, tool_result, observer, timeout_seconds=5.0):
            raise VerificationTimeoutError("Process convergence timed out after 0.1s")
            
    engine.registry.register(SlowStrategy())
    
    step = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="Slow step",
        tool_call=ToolCall(call_id="c1", tool_name="system.slow_tool", arguments={}),
        tool_result=ToolResult(call_id="c1", tool_name="system.slow_tool", success=True),
    )
    
    evaluated = await engine.verify_step(step)
    assert evaluated.outcome == EvaluationOutcome.FAILED
    assert evaluated.verification.status == VerificationStatus.TIMEOUT
    assert evaluated.retryable is True


@pytest.mark.asyncio
async def test_verification_cancellation():
    """Cancelled event immediately stops verification returning CANCELLED status."""
    engine = VerificationEngine()
    cancel_evt = asyncio.Event()
    cancel_evt.set()
    
    step = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="Cancelled step",
        tool_call=ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"path": "test"}),
        tool_result=ToolResult(call_id="c1", tool_name="system.create_folder", success=True),
    )
    
    evaluated = await engine.verify_step(step, cancelled=cancel_evt)
    assert evaluated.outcome == EvaluationOutcome.FAILED
    assert evaluated.verification.status == VerificationStatus.CANCELLED
    assert evaluated.retryable is False


@pytest.mark.asyncio
async def test_invalid_verification_input():
    """Missing tool_call or tool_result gracefully returns FAILED outcome without unhandled exceptions."""
    engine = VerificationEngine()
    step_no_result = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="No result step",
        tool_call=ToolCall(call_id="c1", tool_name="system.open_application", arguments={}),
        tool_result=None,
    )
    evaluated = await engine.verify_step(step_no_result)
    assert evaluated.outcome == EvaluationOutcome.FAILED
    assert evaluated.verification.status == VerificationStatus.FAILED


# ==========================================
# 2. Filesystem Strategy Tests
# ==========================================

@pytest.mark.asyncio
async def test_filesystem_file_and_folder_postconditions(tmp_path: Path):
    """FilesystemVerificationStrategy verifies real existence and absent paths."""
    strategy = FilesystemVerificationStrategy()
    observer = SystemObserver()
    
    test_dir = tmp_path / "valid_test_dir"
    test_dir.mkdir(parents=True, exist_ok=True)
    
    # Existing directory
    t_call = ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"path": str(test_dir)})
    t_res = ToolResult(call_id="c1", tool_name="system.create_folder", success=True, data={"path": str(test_dir)})
    verif = await strategy.verify(t_call, t_res, observer)
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.actual_state["exists"] is True
    assert verif.actual_state["is_directory"] is True
    
    # Missing directory
    missing = tmp_path / "missing_dir"
    t_call_m = ToolCall(call_id="c2", tool_name="system.create_folder", arguments={"path": str(missing)})
    t_res_m = ToolResult(call_id="c2", tool_name="system.create_folder", success=True, data={"path": str(missing)})
    verif_m = await strategy.verify(t_call_m, t_res_m, observer)
    assert verif_m.status == VerificationStatus.FAILED
    assert verif_m.actual_state["exists"] is False


@pytest.mark.asyncio
async def test_file_operations_all_mutations(tmp_path: Path):
    """FileOperationVerificationStrategy verifies rename, copy, move, delete disk postconditions."""
    strategy = FileOperationVerificationStrategy()
    observer = SystemObserver()
    
    src = tmp_path / "op_source.txt"
    dst = tmp_path / "op_dest.txt"
    
    # 1. Rename: Source absent, Destination present
    dst.write_text("content", encoding="utf-8")
    call_rn = ToolCall(call_id="c1", tool_name="system.rename_file", arguments={"source": str(src), "destination": str(dst)})
    res_rn = ToolResult(call_id="c1", tool_name="system.rename_file", success=True, data={"operation": "rename", "source": str(src), "destination": str(dst)})
    v_rn = await strategy.verify(call_rn, res_rn, observer)
    assert v_rn.status == VerificationStatus.VERIFIED
    
    # 2. Copy: Source present, Destination present
    src.write_text("content", encoding="utf-8")
    call_cp = ToolCall(call_id="c2", tool_name="system.copy_file", arguments={"source": str(src), "destination": str(dst)})
    res_cp = ToolResult(call_id="c2", tool_name="system.copy_file", success=True, data={"operation": "copy", "source": str(src), "destination": str(dst)})
    v_cp = await strategy.verify(call_cp, res_cp, observer)
    assert v_cp.status == VerificationStatus.VERIFIED
    
    # 3. Move: Source absent, Destination present
    src.unlink()
    call_mv = ToolCall(call_id="c3", tool_name="system.move_file", arguments={"source": str(src), "destination": str(dst)})
    res_mv = ToolResult(call_id="c3", tool_name="system.move_file", success=True, data={"operation": "move", "source": str(src), "destination": str(dst)})
    v_mv = await strategy.verify(call_mv, res_mv, observer)
    assert v_mv.status == VerificationStatus.VERIFIED
    
    # 4. Delete: Target absent
    dst.unlink()
    call_del = ToolCall(call_id="c4", tool_name="system.delete_file", arguments={"source": str(dst)})
    res_del = ToolResult(call_id="c4", tool_name="system.delete_file", success=True, data={"operation": "delete", "source": str(dst)})
    v_del = await strategy.verify(call_del, res_del, observer)
    assert v_del.status == VerificationStatus.VERIFIED


# ==========================================
# 3. Audio & Display Strategy Tests
# ==========================================

@pytest.mark.asyncio
async def test_volume_exact_and_tolerance():
    """Volume verification validates exact values and values within 2% tolerance."""
    strategy = VolumeVerificationStrategy()
    observer = SystemObserver()
    
    # Exact
    c1 = ToolCall(call_id="c1", tool_name="system.volume_control", arguments={"value": 30})
    r1 = ToolResult(call_id="c1", tool_name="system.volume_control", success=True, data={"volume": 30, "muted": False, "verified": True})
    v1 = await strategy.verify(c1, r1, observer)
    assert v1.status == VerificationStatus.VERIFIED
    assert v1.quality == VerificationQuality.EXACT
    
    # Within 2% tolerance (e.g. quantization to 31)
    c2 = ToolCall(call_id="c2", tool_name="system.volume_control", arguments={"value": 30})
    r2 = ToolResult(call_id="c2", tool_name="system.volume_control", success=True, data={"volume": 31, "muted": False, "verified": True})
    v2 = await strategy.verify(c2, r2, observer)
    assert v2.status == VerificationStatus.VERIFIED
    assert v2.quality == VerificationQuality.STRONG
    assert v2.tolerance == {"volume": 2.0}


@pytest.mark.asyncio
async def test_brightness_tolerance_and_unsupported():
    """Brightness verification handles hardware tolerance and clean unsupported reporting."""
    strategy = BrightnessVerificationStrategy()
    observer = SystemObserver()
    
    # Supported within tolerance
    c1 = ToolCall(call_id="c1", tool_name="system.brightness_control", arguments={"value": 75})
    r1 = ToolResult(call_id="c1", tool_name="system.brightness_control", success=True, data={"brightness": 76, "supported": True, "verified": True})
    v1 = await strategy.verify(c1, r1, observer)
    assert v1.status == VerificationStatus.VERIFIED
    assert v1.quality == VerificationQuality.STRONG
    
    # Hardware unsupported
    c2 = ToolCall(call_id="c2", tool_name="system.brightness_control", arguments={"value": 50})
    r2 = ToolResult(call_id="c2", tool_name="system.brightness_control", success=False, data={"supported": False})
    v2 = await strategy.verify(c2, r2, observer)
    assert v2.status == VerificationStatus.VERIFIED
    assert v2.quality == VerificationQuality.UNSUPPORTED


# ==========================================
# 4. Windows & Process Strategy Tests
# ==========================================

@pytest.mark.asyncio
async def test_window_verification_states():
    """WindowVerificationStrategy verifies completed window state transitions."""
    strategy = WindowVerificationStrategy()
    observer = SystemObserver()
    
    for action, state in [("maximize", "MAXIMIZED"), ("minimize", "MINIMIZED"), ("restore", "NORMAL")]:
        c = ToolCall(call_id="c1", tool_name="system.window_control", arguments={"action": action})
        r = ToolResult(call_id="c1", tool_name="system.window_control", success=True, data={"action": action, "status": "COMPLETED", "current_state": state, "verified": True})
        v = await strategy.verify(c, r, observer)
        assert v.status == VerificationStatus.VERIFIED
        assert v.actual_state["current_state"] == state


@pytest.mark.asyncio
async def test_system_overview_metric_bounds():
    """SystemOverviewVerificationStrategy enforces CPU and RAM bounds [0 - 100]."""
    strategy = SystemOverviewVerificationStrategy()
    observer = SystemObserver()
    
    # Valid
    c1 = ToolCall(call_id="c1", tool_name="system.system_overview", arguments={})
    r1 = ToolResult(call_id="c1", tool_name="system.system_overview", success=True, data={"cpu_percent": 15.2, "memory_percent": 62.4, "process_count": 180, "health_status": "HEALTHY", "verified": True})
    v1 = await strategy.verify(c1, r1, observer)
    assert v1.status == VerificationStatus.VERIFIED
    
    # Out of bounds CPU (e.g. 150%)
    r2 = ToolResult(call_id="c2", tool_name="system.system_overview", success=True, data={"cpu_percent": 150.0, "memory_percent": 50.0, "process_count": 100, "verified": True})
    v2 = await strategy.verify(c1, r2, observer)
    assert v2.status == VerificationStatus.FAILED
    assert "bounds" in v2.evidence.lower()
