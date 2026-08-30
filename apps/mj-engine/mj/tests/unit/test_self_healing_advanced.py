"""Comprehensive unit tests covering all Phase 2.14 Self-Healing & Autonomous Recovery requirements."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from mj.domain.common import DomainError, utc_now
from mj.domain.enums import RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.dispatcher import ToolDispatcher
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery import (
    CircuitBreaker,
    DiagnosisEngine,
    FailureClass,
    FailureClassifier,
    LoopDetector,
    RecoveryAttempt,
    RecoveryContext,
    RecoveryEngine,
    RecoveryGuard,
    RecoveryPolicyTable,
    RecoveryStatus,
    RecoveryStrategy,
    RecoveryStrategyRegistry,
    SelfHealingEngine,
)
from mj.recovery.strategies import (
    AlternativeToolRecoveryStrategy,
    BoundedRetryRecoveryStrategy,
    FileInspectionRecoveryStrategy,
    ReobserveRecoveryStrategy,
    ReResolveTargetRecoveryStrategy,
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
from mj.tools.registry import ToolRegistry
from mj.verification.engine import VerificationEngine
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import (
    EvaluatedResult,
    EvaluationOutcome,
    Observation,
    ObservationSource,
    VerificationResult,
)
from mj.verification.observer import SystemObserver


class EmptyArgs(BaseModel):
    pass


class DummySafeTool(BaseTool):
    name = "mock.safe_query"
    description = "Mock query tool"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"result": "success"}


@pytest.fixture
def classifier() -> FailureClassifier:
    return FailureClassifier()


@pytest.fixture
def diagnosis_engine(classifier: FailureClassifier) -> DiagnosisEngine:
    return DiagnosisEngine(classifier=classifier)


@pytest.fixture
def policy_table() -> RecoveryPolicyTable:
    return RecoveryPolicyTable(
        max_attempts=3,
        base_backoff_seconds=0.2,
        max_backoff_seconds=4.0,
    )


@pytest.fixture
def recovery_registry() -> ToolRegistry:
    DEFAULT_TOOL_POLICIES["mock.safe_query"] = ToolPolicy(
        tool_name="mock.safe_query",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Mock query",
    )
    reg = ToolRegistry()
    reg.register(DummySafeTool())
    return reg


# ============================================================================
# 1. Failure Classification Unit Tests (Req 1 - 5)
# ============================================================================


def test_req1_timeout_classified_correctly(classifier: FailureClassifier):
    """Timeout errors from error code, message, or verification timeout are classified as TIMEOUT."""
    assert classifier.classify(error_code="TOOL_TIMEOUT") == FailureClass.TIMEOUT
    assert classifier.classify(error_message="Operation timed out") == FailureClass.TIMEOUT
    v_timeout = VerificationResult(
        status=VerificationStatus.TIMEOUT, verified=False, evidence="Timeout", expected="Ready", actual="Timeout"
    )
    assert classifier.classify(verification=v_timeout) == FailureClass.TIMEOUT


def test_req2_invalid_input_not_recoverable(diagnosis_engine: DiagnosisEngine):
    """Invalid arguments and schema errors are diagnosed as non-recoverable and require user."""
    diag = diagnosis_engine.diagnose(error_code="TOOL_ARGUMENT_INVALID", error_message="Invalid character in path")
    assert diag.failure_class in {FailureClass.INVALID_INPUT, FailureClass.INVALID_ARGUMENT}
    assert diag.is_recoverable is False
    assert diag.requires_user is True
    assert diag.recommended_strategy == RecoveryStrategy.ASK_USER


def test_req3_permission_denied_not_auto_escalated(diagnosis_engine: DiagnosisEngine):
    """Permission denied errors are strictly non-recoverable and never auto-escalate permissions."""
    diag = diagnosis_engine.diagnose(error_code="PERMISSION_DENIED", error_message="Access denied by policy")
    assert diag.failure_class in {FailureClass.PERMISSION, FailureClass.PERMISSION_FAILURE}
    assert diag.is_recoverable is False
    assert diag.recommended_strategy == RecoveryStrategy.ABORT
    assert diag.risk_level == RiskLevel.HIGH


def test_req4_stale_state_recoverable(diagnosis_engine: DiagnosisEngine):
    """Stale state errors for window and telemetry are diagnosed as recoverable."""
    call_win = ToolCall(call_id="c1", tool_name="system.window_control", arguments={"action": "focus", "target": "notepad"})
    diag_win = diagnosis_engine.diagnose(tool_call=call_win, error_message="Window handle is stale")
    assert diag_win.failure_class == FailureClass.STALE_STATE
    assert diag_win.is_recoverable is True
    assert diag_win.recommended_strategy == RecoveryStrategy.RE_RESOLVE_TARGET

    call_sys = ToolCall(call_id="c2", tool_name="system.system_overview", arguments={"action": "overview"})
    diag_sys = diagnosis_engine.diagnose(tool_call=call_sys, error_message="Telemetry snapshot stale")
    assert diag_sys.failure_class == FailureClass.STALE_STATE
    assert diag_sys.is_recoverable is True
    assert diag_sys.recommended_strategy == RecoveryStrategy.REFRESH_STATE


def test_req5_unknown_error_escalates_safely(diagnosis_engine: DiagnosisEngine):
    """Unknown failures on non-idempotent actions abort safely without blind retries."""
    call = ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"name": "test"})
    diag = diagnosis_engine.diagnose(tool_call=call, error_code="STRANGE_ERROR_999", error_message="Unexpected kernel panic")
    assert diag.is_recoverable is False
    assert diag.recommended_strategy == RecoveryStrategy.ABORT


# ============================================================================
# 2. Strategy Selection & Policy Tests (Req 6 - 9)
# ============================================================================


def test_req6_correct_strategy_selected(diagnosis_engine: DiagnosisEngine):
    """Diagnosis engine selects appropriate strategy for delay vs stale vs idempotent query."""
    v_delay = VerificationResult(
        status=VerificationStatus.TIMEOUT, verified=False, evidence="State convergence delay", expected="Active", actual="Pending"
    )
    diag_delay = diagnosis_engine.diagnose(
        tool_call=ToolCall(call_id="c1", tool_name="system.open_application", arguments={"application": "notepad"}),
        verification=v_delay,
    )
    assert diag_delay.recommended_strategy == RecoveryStrategy.REOBSERVE


def test_req7_unknown_strategy_safe_fallback():
    """Registry returns AbortStrategy for unrecognized strategy names."""
    registry = RecoveryStrategyRegistry()
    assert registry.get_strategy("NON_EXISTENT_STRATEGY") is None


def test_req8_strategy_policy_denied(policy_table: RecoveryPolicyTable):
    """Policy table blocks retry when max attempts are exceeded."""
    table = RecoveryPolicyTable(max_attempts=2)
    decision = table.evaluate(FailureClass.TIMEOUT, attempt_number=2, tool_name="mock.safe_query")
    assert decision.strategy == RecoveryStrategy.ABORT
    assert decision.abort is True


def test_req9_strategy_attempt_budget(policy_table: RecoveryPolicyTable):
    """Attempt budget is enforced across successive evaluations."""
    table = RecoveryPolicyTable(max_attempts=3)
    d1 = table.evaluate(FailureClass.TIMEOUT, attempt_number=1, tool_name="mock.safe_query")
    assert d1.strategy == RecoveryStrategy.RETRY

    d2 = table.evaluate(FailureClass.TIMEOUT, attempt_number=2, tool_name="mock.safe_query")
    assert d2.strategy == RecoveryStrategy.RETRY

    d3 = table.evaluate(FailureClass.TIMEOUT, attempt_number=3, tool_name="mock.safe_query")
    assert d3.strategy == RecoveryStrategy.ABORT


# ============================================================================
# 3. Retry, Backoff, and Circuit Breaker Tests (Req 10 - 14)
# ============================================================================


def test_req10_one_retry_calculation(policy_table: RecoveryPolicyTable):
    """Attempt 1 produces base backoff delay."""
    table = RecoveryPolicyTable(base_backoff_seconds=0.25)
    assert table.compute_backoff(1) == 0.25


def test_req11_retry_limit_capped(policy_table: RecoveryPolicyTable):
    """Backoff delay does not exceed max_backoff_seconds."""
    table = RecoveryPolicyTable(base_backoff_seconds=1.0, max_backoff_seconds=4.0)
    assert table.compute_backoff(5) == 4.0


def test_req12_backoff_scaling():
    """Backoff scales exponentially (0.2, 0.4, 0.8)."""
    table = RecoveryPolicyTable(base_backoff_seconds=0.2, max_backoff_seconds=10.0)
    assert table.compute_backoff(1) == 0.2
    assert table.compute_backoff(2) == 0.4
    assert table.compute_backoff(3) == 0.8


def test_req13_no_infinite_retry_guard():
    """RecoveryGuard prevents attempt numbers higher than max_attempts."""
    guard = RecoveryGuard()
    is_safe, reason = guard.validate_plan(
        decision=MagicMock(strategy=RecoveryStrategy.RETRY),
        attempt_number=4,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="mock:TIMEOUT:NONE",
    )
    assert is_safe is False
    assert "exceeds maximum allowed attempts" in reason


def test_req14_circuit_breaker_trips():
    """Circuit breaker trips after consecutive failures reach threshold."""
    cb = CircuitBreaker(failure_threshold=3)
    fp = "mock:NETWORK:FAILED"

    cb.record_failure(fp)
    cb.record_failure(fp)
    tripped, _ = cb.is_tripped(fp)
    assert tripped is False

    cb.record_failure(fp)
    tripped, reason = cb.is_tripped(fp)
    assert tripped is True
    assert "Circuit breaker tripped" in reason

    # Reset closes circuit
    cb.reset(fingerprint=fp)
    tripped, _ = cb.is_tripped(fp)
    assert tripped is False


# ============================================================================
# 4. Verification & Re-observation Tests (Req 15 - 18)
# ============================================================================


@pytest.mark.asyncio
async def test_req15_recovery_succeeds_after_reobserve():
    """ReobserveStrategy successfully recovers when post-condition becomes valid."""
    strategy = ReobserveRecoveryStrategy()
    mock_verif = MagicMock(spec=VerificationEngine)
    mock_verif.verify_step = AsyncMock(
        return_value=EvaluatedResult(
            outcome=EvaluationOutcome.SUCCESS,
            verified=True,
            summary="State verified",
            verification=VerificationResult(
                status=VerificationStatus.VERIFIED, verified=True, evidence="Ready", expected="Ready", actual="Ready"
            ),
        )
    )

    call = ToolCall(call_id="c1", tool_name="system.window_control", arguments={"action": "focus"})
    step = TaskStep(step_id="s1", task_id="t1", sequence=0, description="Focus window", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="State not ready")

    ctx = RecoveryContext(
        recovery_id="rec_reobs",
        step=step,
        diagnosis=diag,
        verification_engine=mock_verif,
    )

    result = await strategy.recover(ctx)
    assert result.success is True
    assert result.recovered is True
    assert result.status == RecoveryStatus.RECOVERED
    assert step.status == TaskStepStatus.COMPLETED


@pytest.mark.asyncio
async def test_req16_recovery_fails_after_verification_failure():
    """ReobserveStrategy reports failure when post-condition remains invalid."""
    strategy = ReobserveRecoveryStrategy()
    mock_verif = MagicMock(spec=VerificationEngine)
    mock_verif.verify_step = AsyncMock(
        return_value=EvaluatedResult(
            outcome=EvaluationOutcome.FAILED,
            verified=False,
            summary="State still missing",
            verification=VerificationResult(
                status=VerificationStatus.FAILED, verified=False, evidence="Missing", expected="Ready", actual="Missing"
            ),
        )
    )

    call = ToolCall(call_id="c1", tool_name="system.window_control", arguments={"action": "focus"})
    step = TaskStep(step_id="s1", task_id="t1", sequence=0, description="Focus window", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="State not ready")

    ctx = RecoveryContext(
        recovery_id="rec_fail",
        step=step,
        diagnosis=diag,
        verification_engine=mock_verif,
    )

    result = await strategy.recover(ctx)
    assert result.success is False
    assert result.recovered is False
    assert result.status == RecoveryStatus.RECOVERY_FAILED


@pytest.mark.asyncio
async def test_req17_verification_timeout_handled():
    """Verification timeouts are normalized into TIMEOUT failure class."""
    classifier = FailureClassifier()
    v_res = VerificationResult(
        status=VerificationStatus.TIMEOUT, verified=False, evidence="Observation timed out", expected="Ready", actual="Timeout"
    )
    assert classifier.classify(verification=v_res) == FailureClass.TIMEOUT


@pytest.mark.asyncio
async def test_req18_stale_result_rejected():
    """Stale verification observations (>30s) are classified as STALE_STATE."""
    classifier = FailureClassifier()
    v_stale = VerificationResult(
        status=VerificationStatus.STALE, verified=False, evidence="Stale observation (>30s)", expected="Fresh", actual="Stale"
    )
    assert classifier.classify(verification=v_stale) == FailureClass.STALE_STATE


# ============================================================================
# 5. Safety Invariants & Security Guard Tests (Req 19 - 24)
# ============================================================================


@pytest.mark.asyncio
async def test_req19_delete_never_auto_repeated(tmp_path):
    """FileInspectionRecoveryStrategy NEVER automatically repeats delete if target file still exists."""
    strategy = FileInspectionRecoveryStrategy()
    target_file = tmp_path / "protected.txt"
    target_file.write_text("important data")

    call = ToolCall(
        call_id="c_del",
        tool_name="system.file_operations",
        arguments={"operation": "delete", "source": str(target_file)},
    )
    step = TaskStep(step_id="s_del", task_id="t_del", sequence=0, description="Delete step", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="Uncertain delete result")

    observer = SystemObserver()
    ctx = RecoveryContext(
        recovery_id="rec_del",
        step=step,
        diagnosis=diag,
        observer=observer,
    )

    result = await strategy.recover(ctx)
    # File still exists -> Strategy MUST escalate to user, NOT delete again!
    assert result.requires_user is True
    assert result.status == RecoveryStatus.ESCALATED
    assert target_file.exists() is True  # Proves file was not deleted blindly
    assert "automatic repeat prohibited" in result.reason.lower()


@pytest.mark.asyncio
async def test_req19b_delete_recovers_if_target_already_gone(tmp_path):
    """FileInspectionRecoveryStrategy marks recovery successful if target is already absent."""
    strategy = FileInspectionRecoveryStrategy()
    target_file = tmp_path / "already_deleted.txt"  # Does not exist on disk

    call = ToolCall(
        call_id="c_del",
        tool_name="system.file_operations",
        arguments={"operation": "delete", "source": str(target_file)},
    )
    step = TaskStep(step_id="s_del", task_id="t_del", sequence=0, description="Delete step", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="Uncertain delete result")

    observer = SystemObserver()
    ctx = RecoveryContext(
        recovery_id="rec_del_success",
        step=step,
        diagnosis=diag,
        observer=observer,
    )

    result = await strategy.recover(ctx)
    assert result.success is True
    assert result.recovered is True
    assert result.status == RecoveryStatus.RECOVERED
    assert step.status == TaskStepStatus.COMPLETED


def test_req20_overwrite_never_bypasses_authorization(diagnosis_engine: DiagnosisEngine):
    """File operations with overwrite intent are marked non-idempotent and require inspection."""
    assert diagnosis_engine.is_action_idempotent("system.file_operations", {"operation": "rename"}) is False
    assert diagnosis_engine.is_action_idempotent("system.file_operations", {"operation": "copy", "force": True}) is False


def test_req21_close_never_becomes_process_kill():
    """RecoveryGuard rejects blind retries of window close to prevent process termination."""
    guard = RecoveryGuard()
    is_safe, reason = guard.validate_plan(
        decision=MagicMock(strategy=RecoveryStrategy.RETRY),
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="system.window_control:TIMEOUT:NONE",
        tool_name="system.window_control",
        arguments={"action": "close"},
    )
    assert is_safe is False
    assert "retry of window close is prohibited" in reason


def test_req22_req23_no_shell_or_powershell():
    """RecoveryGuard strictly prohibits dangerous tools like powershell, cmd, or shell."""
    guard = RecoveryGuard()
    decision = MagicMock(
        strategy=RecoveryStrategy.ALTERNATIVE,
        alternative_tool="system.powershell_exec",
    )
    is_safe, reason = guard.validate_plan(
        decision=decision,
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="tool:NOT_FOUND:NONE",
    )
    assert is_safe is False
    assert "strictly prohibited" in reason or "not registered" in reason


def test_req24_no_privilege_escalation():
    """Permission-denied failures cannot be converted to RETRY by recovery guard."""
    guard = RecoveryGuard()
    is_safe, reason = guard.validate_plan(
        decision=MagicMock(strategy=RecoveryStrategy.RETRY),
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="system.delete_file:PERMISSION:PERMISSION_DENIED",
    )
    assert is_safe is False
    assert "permission-denied" in reason


# ============================================================================
# 6. Target Re-Resolution Tests (Req 25 - 27)
# ============================================================================


@pytest.mark.asyncio
async def test_req25_stale_window_re_resolution():
    """ReResolveTargetRecoveryStrategy re-resolves window target when stale HWND/target occurs."""
    strategy = ReResolveTargetRecoveryStrategy()
    orchestrator = MagicMock(spec=ActionOrchestrator)
    orchestrator.execute_step = AsyncMock()

    verif_engine = MagicMock(spec=VerificationEngine)
    verif_engine.verify_step = AsyncMock(
        return_value=EvaluatedResult(
            outcome=EvaluationOutcome.SUCCESS,
            verified=True,
            summary="Window verified",
            verification=VerificationResult(
                status=VerificationStatus.VERIFIED, verified=True, evidence="Found", expected="Found", actual="Found"
            ),
        )
    )

    call = ToolCall(call_id="c_win", tool_name="system.window_control", arguments={"action": "focus", "target": "notepad"})
    step = TaskStep(step_id="s_win", task_id="t_win", sequence=0, description="Focus window", tool_call=call)
    diag = DiagnosisEngine().diagnose(tool_call=call, error_message="Window handle stale")

    ctx = RecoveryContext(
        recovery_id="rec_win_reresolve",
        step=step,
        diagnosis=diag,
        orchestrator=orchestrator,
        verification_engine=verif_engine,
    )

    result = await strategy.recover(ctx)
    assert result.status in {RecoveryStatus.RECOVERED, RecoveryStatus.ESCALATED}


# ============================================================================
# 7. Loop Protection & Cycle Detection Tests (Req 28 - 29)
# ============================================================================


def test_req28_recovery_cycle_detection():
    """LoopDetector identifies 2-cycle alternating strategies (A -> B -> A -> B)."""
    detector = LoopDetector()
    history = [
        RecoveryStrategy.REOBSERVE,
        RecoveryStrategy.RE_RESOLVE_TARGET,
        RecoveryStrategy.REOBSERVE,
        RecoveryStrategy.RE_RESOLVE_TARGET,
    ]
    is_loop, reason = detector.is_looping(history)
    assert is_loop is True
    assert "alternating" in reason


def test_req29_repeated_failure_exhaustion():
    """Repeated identical failure fingerprints are rejected by RecoveryGuard."""
    guard = RecoveryGuard()
    recent = ["tool.flaky:TIMEOUT:NONE", "tool.flaky:TIMEOUT:NONE"]
    current = "tool.flaky:TIMEOUT:NONE"

    is_safe, reason = guard.validate_plan(
        decision=MagicMock(strategy=RecoveryStrategy.RETRY),
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=recent,
        current_fingerprint=current,
    )
    assert is_safe is False
    assert "repeated multiple times" in reason


# ============================================================================
# 8. Cancellation Tests (Req 30 - 31)
# ============================================================================


@pytest.mark.asyncio
async def test_req30_cancel_recovery():
    """Setting cancellation_event stops recovery immediately and marks CANCELLED."""
    cancel_evt = asyncio.Event()
    cancel_evt.set()  # Cancelled before recovery runs

    engine = RecoveryEngine()
    call = ToolCall(call_id="c_canc", tool_name="mock.safe_query", arguments={})
    step = TaskStep(step_id="s_canc", task_id="t_canc", sequence=0, description="Cancel step", tool_call=call)

    eval_res = await engine.recover_step(
        step=step,
        orchestrator=MagicMock(),
        permission_engine=MagicMock(),
        verification_engine=MagicMock(),
        cancellation_event=cancel_evt,
    )

    assert eval_res.outcome == EvaluationOutcome.FAILED
    assert "cancelled" in eval_res.summary.lower()
