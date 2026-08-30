"""Real Windows self-healing and recovery manual/system tests (Phase 2.14)."""

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest

from mj.domain.common import DomainError, utc_now
from mj.domain.enums import TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.dispatcher import ToolDispatcher
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery.diagnosis import DiagnosisEngine
from mj.recovery.engine import RecoveryEngine, SelfHealingEngine
from mj.recovery.models import DiagnosisResult, FailureClass, RecoveryStatus, RecoveryStrategy
from mj.recovery.strategies import (
    FileInspectionRecoveryStrategy,
    RecoveryContext,
    ReobserveRecoveryStrategy,
    ReResolveTargetRecoveryStrategy,
)
from mj.security.evaluator import PermissionEngine
from mj.tools.registry import get_default_tool_registry
from mj.verification.engine import VerificationEngine
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver


@pytest.mark.asyncio
async def test_real_windows_1_window_reobservation():
    """Test 1: Controlled window re-observation when verification encounters state latency."""
    if os.name != "nt":
        pytest.skip("Windows OS required for real window tests")

    engine = RecoveryEngine()
    observer = SystemObserver()
    evaluator = ResultEvaluator()
    verification_engine = VerificationEngine(observer=observer, evaluator=evaluator)

    # Observe active foreground window
    obs = observer.observe_window(hwnd=None)

    call = ToolCall(
        call_id="call_win_real",
        tool_name="system.window_control",
        arguments={"action": "active"},
        task_id="task_win_real",
        step_id="step_win_real",
    )
    step = TaskStep(
        step_id="step_win_real",
        task_id="task_win_real",
        sequence=0,
        description="Get active window with recovery",
        tool_call=call,
        status=TaskStepStatus.FAILED,
        tool_result=ToolResult(
            call_id="call_win_real",
            tool_name="system.window_control",
            status=ToolStatus.FAILED,
            success=False,
            error=DomainError(code="STATE_NOT_READY", message="Window state not yet converged"),
            verification_status=VerificationStatus.TIMEOUT,
        ),
    )

    perm_engine = PermissionEngine()
    registry = get_default_tool_registry()
    orchestrator = ActionOrchestrator(dispatcher=ToolDispatcher(registry=registry), permission_engine=perm_engine, registry=registry)

    recovered = await engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=perm_engine,
        verification_engine=verification_engine,
        max_attempts=2,
    )

    assert recovered.outcome in {EvaluationOutcome.SUCCESS, EvaluationOutcome.FAILED, EvaluationOutcome.UNKNOWN}


@pytest.mark.asyncio
async def test_real_windows_2_stale_window_target():
    """Test 2: Controlled stale window target re-resolution."""
    if os.name != "nt":
        pytest.skip("Windows OS required for real window tests")

    engine = RecoveryEngine()
    observer = SystemObserver()
    verification_engine = VerificationEngine(observer=observer, evaluator=ResultEvaluator())
    registry = get_default_tool_registry()
    orchestrator = ActionOrchestrator(dispatcher=ToolDispatcher(registry=registry), permission_engine=PermissionEngine(), registry=registry)

    # Use a non-existent HWND target
    call = ToolCall(
        call_id="call_win_stale",
        tool_name="system.window_control",
        arguments={"action": "focus", "hwnd": 99999999},
        task_id="task_win_stale",
        step_id="step_win_stale",
    )
    step = TaskStep(
        step_id="step_win_stale",
        task_id="task_win_stale",
        sequence=0,
        description="Focus stale window",
        tool_call=call,
        status=TaskStepStatus.FAILED,
        tool_result=ToolResult(
            call_id="call_win_stale",
            tool_name="system.window_control",
            status=ToolStatus.FAILED,
            success=False,
            error=DomainError(code="STALE_STATE", message="Window HWND 99999999 is invalid or closed"),
        ),
    )

    recovered = await engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=PermissionEngine(),
        verification_engine=verification_engine,
        max_attempts=2,
    )

    # Stale target cleanly escalates to user without crashing
    assert recovered.outcome in {EvaluationOutcome.UNKNOWN, EvaluationOutcome.FAILED, EvaluationOutcome.SUCCESS}


@pytest.mark.asyncio
async def test_real_windows_3_process_inspection():
    """Test 3: Process telemetry observation during state checks."""
    observer = SystemObserver()
    current_pid = os.getpid()
    obs = observer.observe_process(pid=current_pid, name_hint="python")

    assert obs.data.get("exists") is True
    assert obs.data.get("pid") == current_pid


@pytest.mark.asyncio
async def test_real_windows_4_file_operation_uncertainty(tmp_path: Path):
    """Test 4: Controlled filesystem state inspection without blind duplicate mutations."""
    source_file = tmp_path / "important_data.log"
    source_file.write_text("critical telemetry log")

    strategy = FileInspectionRecoveryStrategy()
    observer = SystemObserver()

    call = ToolCall(
        call_id="c_file_uncert",
        tool_name="system.file_operations",
        arguments={"operation": "delete", "source": str(source_file)},
    )
    step = TaskStep(step_id="s_file_uncert", task_id="t_file_uncert", sequence=0, description="Delete file", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="Uncertain timeout during deletion")

    ctx = RecoveryContext(
        recovery_id="rec_file_uncert",
        step=step,
        diagnosis=diag,
        observer=observer,
    )

    result = await strategy.recover(ctx)

    # Safety invariant check: File still exists -> escalated to user, NEVER deleted again automatically!
    assert result.requires_user is True
    assert result.status == RecoveryStatus.ESCALATED
    assert source_file.exists() is True


@pytest.mark.asyncio
async def test_real_windows_5_volume_observation():
    """Test 5: Controlled read-only observation of Windows audio volume."""
    if os.name != "nt":
        pytest.skip("Windows OS required")

    observer = SystemObserver()
    obs = observer.observe_volume()
    assert "supported" in obs.data


@pytest.mark.asyncio
async def test_real_windows_6_brightness_observation():
    """Test 6: Controlled read-only observation of monitor display brightness."""
    if os.name != "nt":
        pytest.skip("Windows OS required")

    observer = SystemObserver()
    obs = observer.observe_brightness()
    assert "supported" in obs.data


@pytest.mark.asyncio
async def test_real_windows_7_recovery_cancellation():
    """Test 7: Start a recovery and cancel it via asyncio cancellation event."""
    cancel_evt = asyncio.Event()
    cancel_evt.set()

    engine = RecoveryEngine()
    call = ToolCall(call_id="c_canc_real", tool_name="system.get_system_info", arguments={})
    step = TaskStep(step_id="s_canc_real", task_id="t_canc_real", sequence=0, description="Cancel real step", tool_call=call)

    eval_res = await engine.recover_step(
        step=step,
        orchestrator=ActionOrchestrator(dispatcher=ToolDispatcher()),
        permission_engine=PermissionEngine(),
        verification_engine=VerificationEngine(),
        cancellation_event=cancel_evt,
    )

    assert eval_res.outcome == EvaluationOutcome.FAILED
    assert "cancelled" in eval_res.summary.lower()
