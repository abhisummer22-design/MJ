"""Comprehensive unit, scenario, and security tests for Observation, Verification & Result Evaluation (Phase 1 / Step 1.13)."""

import os
from pathlib import Path

import pytest

from mj.domain.enums import TaskStepStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.events import register_execution_listener, unregister_execution_listener
from mj.verification import (
    EvaluatedResult,
    EvaluationOutcome,
    FilesystemVerificationStrategy,
    ProcessVerificationStrategy,
    ResultEvaluator,
    StructureValidationStrategy,
    SystemObserver,
    VerificationEngine,
    VerificationRegistry,
    VerificationResult,
    sanitize_evidence_payload,
)


@pytest.fixture
def observer() -> SystemObserver:
    return SystemObserver()


@pytest.fixture
def evaluator() -> ResultEvaluator:
    return ResultEvaluator()


@pytest.fixture
def registry() -> VerificationRegistry:
    reg = VerificationRegistry()
    reg.register(FilesystemVerificationStrategy())
    reg.register(ProcessVerificationStrategy())
    reg.register(StructureValidationStrategy())
    return reg


@pytest.fixture
def engine(registry: VerificationRegistry, observer: SystemObserver, evaluator: ResultEvaluator) -> VerificationEngine:
    return VerificationEngine(registry=registry, observer=observer, evaluator=evaluator)


# ==========================================
# 1. Observation & Evidence Sanitization
# ==========================================


def test_sanitize_evidence_payload():
    """Secrets, API keys, tokens, and passwords in evidence are cleanly redacted."""
    raw_evidence = {
        "path": "C:\\safe\\folder",
        "api_key": "sk-12345678901234567890abcdef",
        "nested": {
            "token": "AIzaSyD-1234567890123456789012345678901",
            "password": "supersecretpassword",
            "safe_val": "data",
        },
        "raw_string": "Header Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz attached",
    }

    clean = sanitize_evidence_payload(raw_evidence)

    assert clean["path"] == "C:\\safe\\folder"
    assert clean["api_key"] == "[REDACTED]"
    assert clean["nested"]["token"] == "[REDACTED]"
    assert clean["nested"]["password"] == "[REDACTED]"
    assert clean["nested"]["safe_val"] == "data"
    assert "[REDACTED_SECRET]" in clean["raw_string"]


def test_observe_filesystem_read_only(tmp_path: Path, observer: SystemObserver):
    """observe_filesystem accurately captures directory existence without modifying state."""
    test_dir = tmp_path / "obs_test_dir"
    test_dir.mkdir()

    obs = observer.observe_filesystem(test_dir)

    assert obs.data["exists"] is True
    assert obs.data["is_directory"] is True
    assert obs.data["is_file"] is False


def test_observe_nonexistent_filesystem_does_not_create(tmp_path: Path, observer: SystemObserver):
    """Observing non-existent path reports False and does NOT create the directory."""
    non_existent = tmp_path / "non_existent_folder"

    obs = observer.observe_filesystem(non_existent)

    assert obs.data["exists"] is False
    assert not non_existent.exists()  # Zero side-effects invariant


# ==========================================
# 2. Filesystem Verification Strategy
# ==========================================


@pytest.mark.asyncio
async def test_filesystem_verification_success(tmp_path: Path, observer: SystemObserver):
    """FilesystemVerificationStrategy verifies existing directory as VERIFIED."""
    test_dir = tmp_path / "verified_dir"
    test_dir.mkdir()

    strategy = FilesystemVerificationStrategy()
    call = ToolCall(
        call_id="c1", tool_name="system.create_folder", arguments={"path": str(tmp_path), "name": "verified_dir"}
    )
    res = ToolResult(call_id="c1", tool_name="system.create_folder", success=True, data={"path": str(test_dir)})

    v_result = await strategy.verify(call, res, observer)

    assert v_result.status == VerificationStatus.VERIFIED
    assert v_result.verified is True
    assert "verified on filesystem" in v_result.evidence


@pytest.mark.asyncio
async def test_filesystem_verification_disproves_fake_success(tmp_path: Path, observer: SystemObserver):
    """If tool claimed success but directory does not exist on disk, verification returns FAILED."""
    missing_dir = tmp_path / "ghost_folder"

    strategy = FilesystemVerificationStrategy()
    call = ToolCall(
        call_id="c2", tool_name="system.create_folder", arguments={"path": str(tmp_path), "name": "ghost_folder"}
    )
    # Fake tool result claiming success
    res = ToolResult(call_id="c2", tool_name="system.create_folder", success=True, data={"path": str(missing_dir)})

    v_result = await strategy.verify(call, res, observer)

    assert v_result.status == VerificationStatus.FAILED
    assert v_result.verified is True
    assert "does not exist" in v_result.evidence
    assert v_result.error is not None


# ==========================================
# 3. Process Verification Strategy
# ==========================================


@pytest.mark.asyncio
async def test_process_verification_success(observer: SystemObserver):
    """ProcessVerificationStrategy verifies currently active process PID as VERIFIED."""
    current_pid = os.getpid()

    strategy = ProcessVerificationStrategy()
    call = ToolCall(call_id="c3", tool_name="system.open_application", arguments={"application": "Python"})
    res = ToolResult(
        call_id="c3",
        tool_name="system.open_application",
        success=True,
        data={"pid": current_pid, "application": "Python"},
    )

    v_result = await strategy.verify(call, res, observer, timeout_seconds=1.0)

    assert v_result.status == VerificationStatus.VERIFIED
    assert v_result.verified is True
    assert f"PID: {current_pid}" in v_result.evidence


@pytest.mark.asyncio
async def test_process_verification_fails_for_dead_pid(observer: SystemObserver):
    """ProcessVerificationStrategy fails when PID is non-existent/dead."""
    dead_pid = 99999999  # Non-existent PID

    strategy = ProcessVerificationStrategy()
    call = ToolCall(call_id="c4", tool_name="system.open_application", arguments={"application": "DeadApp"})
    res = ToolResult(
        call_id="c4",
        tool_name="system.open_application",
        success=True,
        data={"pid": dead_pid, "application": "DeadApp"},
    )

    v_result = await strategy.verify(call, res, observer, timeout_seconds=0.2)

    assert v_result.status == VerificationStatus.FAILED
    assert v_result.verified is True
    assert "was not detected" in v_result.evidence


@pytest.mark.asyncio
async def test_process_verification_unknown_when_no_pid(observer: SystemObserver):
    """ProcessVerificationStrategy returns UNKNOWN when result contains no PID."""
    strategy = ProcessVerificationStrategy()
    call = ToolCall(call_id="c5", tool_name="system.open_application", arguments={"application": "AppWithoutPid"})
    res = ToolResult(call_id="c5", tool_name="system.open_application", success=True, data={})

    v_result = await strategy.verify(call, res, observer)

    assert v_result.status == VerificationStatus.UNKNOWN
    assert v_result.verified is False


# ==========================================
# 4. Structure Validation Strategy
# ==========================================


@pytest.mark.asyncio
async def test_structure_validation_success(observer: SystemObserver):
    """StructureValidationStrategy validates schema for system.get_system_info."""
    strategy = StructureValidationStrategy()
    call = ToolCall(call_id="c6", tool_name="system.get_system_info", arguments={})
    res = ToolResult(
        call_id="c6",
        tool_name="system.get_system_info",
        success=True,
        data={"os": "Windows", "cpu_cores": 8, "python_version": "3.12.7"},
    )

    v_result = await strategy.verify(call, res, observer)

    assert v_result.status == VerificationStatus.VERIFIED
    assert v_result.verified is True


@pytest.mark.asyncio
async def test_structure_validation_missing_keys_fails(observer: SystemObserver):
    """StructureValidationStrategy fails when required schema keys are missing."""
    strategy = StructureValidationStrategy()
    call = ToolCall(call_id="c7", tool_name="system.get_system_info", arguments={})
    res = ToolResult(
        call_id="c7",
        tool_name="system.get_system_info",
        success=True,
        data={"incomplete_key": "val"},  # Missing os, cpu_cores, python_version
    )

    v_result = await strategy.verify(call, res, observer)

    assert v_result.status == VerificationStatus.FAILED
    assert "missing" in v_result.evidence.lower()


# ==========================================
# 5. ResultEvaluator Mapping & Aggregation
# ==========================================


def test_evaluator_verified_success(evaluator: ResultEvaluator):
    """evaluate() maps (success=True, VERIFIED) -> EvaluationOutcome.SUCCESS."""
    tool_res = ToolResult(call_id="c", tool_name="tool", success=True, data={})
    verif_res = VerificationResult(
        status=VerificationStatus.VERIFIED,
        verified=True,
        evidence="Evidence verified",
        expected="Valid",
        actual="Valid",
    )

    evaluated = evaluator.evaluate(tool_res, verif_res)

    assert evaluated.outcome == EvaluationOutcome.SUCCESS
    assert evaluated.verified is True


def test_evaluator_disproved_failure(evaluator: ResultEvaluator):
    """evaluate() maps (success=True, FAILED) -> EvaluationOutcome.FAILED."""
    tool_res = ToolResult(call_id="c", tool_name="tool", success=True, data={})
    verif_res = VerificationResult(
        status=VerificationStatus.FAILED,
        verified=True,
        evidence="Evidence failed",
        expected="Valid",
        actual="Missing",
        error="Target not found",
    )

    evaluated = evaluator.evaluate(tool_res, verif_res)

    assert evaluated.outcome == EvaluationOutcome.FAILED
    assert evaluated.verified is True
    assert evaluated.user_action_required is True


def test_evaluator_inconclusive_unknown(evaluator: ResultEvaluator):
    """evaluate() maps (success=True, UNKNOWN) -> EvaluationOutcome.UNKNOWN."""
    tool_res = ToolResult(call_id="c", tool_name="tool", success=True, data={})
    verif_res = VerificationResult(
        status=VerificationStatus.UNKNOWN,
        verified=False,
        evidence="No PID",
        expected="PID",
        actual="None",
    )

    evaluated = evaluator.evaluate(tool_res, verif_res)

    assert evaluated.outcome == EvaluationOutcome.UNKNOWN
    assert evaluated.verified is False


def test_evaluator_aggregation(evaluator: ResultEvaluator):
    """aggregate_step_evaluations aggregates full success, full failure, and partial success."""
    e_success = EvaluatedResult(outcome=EvaluationOutcome.SUCCESS, verified=True, summary="Step 1 ok")
    e_fail = EvaluatedResult(outcome=EvaluationOutcome.FAILED, verified=True, summary="Step 2 fail")

    # 1. All Success
    agg1 = evaluator.aggregate_step_evaluations([e_success, e_success])
    assert agg1.outcome == EvaluationOutcome.SUCCESS
    assert agg1.verified is True

    # 2. Mixed -> PARTIAL_SUCCESS
    agg2 = evaluator.aggregate_step_evaluations([e_success, e_fail])
    assert agg2.outcome == EvaluationOutcome.PARTIAL_SUCCESS
    assert agg2.verified is False

    # 3. All Failed
    agg3 = evaluator.aggregate_step_evaluations([e_fail, e_fail])
    assert agg3.outcome == EvaluationOutcome.FAILED


# ==========================================
# 6. Full VerificationEngine Integration
# ==========================================


@pytest.mark.asyncio
async def test_verification_engine_full_pipeline(tmp_path: Path, engine: VerificationEngine):
    """VerificationEngine verifies TaskStep, updates status to COMPLETED, and emits events."""
    events_recorded = []

    async def listener(evt):
        events_recorded.append(evt)

    register_execution_listener(listener)
    try:
        test_dir = tmp_path / "pipeline_dir"
        test_dir.mkdir()

        call = ToolCall(
            call_id="c_pipe",
            tool_name="system.create_folder",
            arguments={"path": str(tmp_path), "name": "pipeline_dir"},
        )
        res = ToolResult(
            call_id="c_pipe",
            tool_name="system.create_folder",
            success=True,
            data={"path": str(test_dir)},
            verification_status=VerificationStatus.PENDING,
        )
        step = TaskStep(
            step_id="step_pipe",
            task_id="task_pipe",
            sequence=0,
            description="Create folder pipeline",
            tool_call=call,
            tool_result=res,
            status=TaskStepStatus.RUNNING,
        )

        evaluated = await engine.verify_step(step)

        # Verification asserts
        assert evaluated.outcome == EvaluationOutcome.SUCCESS
        assert evaluated.verified is True
        assert res.verification_status == VerificationStatus.VERIFIED
        assert step.status == TaskStepStatus.COMPLETED

        # WebSocket events asserts
        assert any(e["type"] == "VERIFICATION_STARTED" for e in events_recorded)
        assert any(e["type"] == "VERIFICATION_RESULT" for e in events_recorded)
    finally:
        unregister_execution_listener(listener)
