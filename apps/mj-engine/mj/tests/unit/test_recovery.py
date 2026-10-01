"""Comprehensive unit, integration, and security tests for Self-Healing & Failure Recovery (Phase 1 / Step 1.14)."""

from typing import Any

import pytest
from pydantic import BaseModel

from mj.domain.common import DomainError
from mj.domain.enums import RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import (
    ActionOrchestrator,
    ExecutionContext,
    ToolDispatcher,
    register_execution_listener,
    unregister_execution_listener,
)
from mj.recovery import (
    FailureClass,
    FailureClassifier,
    RecoveryDecision,
    RecoveryEngine,
    RecoveryGuard,
    RecoveryPolicyTable,
    RecoveryStrategy,
)
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    SideEffectType,
)
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry
from mj.verification.engine import VerificationEngine
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver


class EmptyMockArgs(BaseModel):
    """Empty argument schema for mock tools."""


class FlakyMockTool(BaseTool):
    """Tool that fails on attempt 1 with timeout, then succeeds on attempt 2."""

    name = "mock.flaky_tool"
    description = "Flaky tool for recovery testing"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyMockArgs
    default_timeout_seconds = 5.0

    def __init__(self) -> None:
        self.call_count = 0

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        self.call_count += 1
        if self.call_count == 1:
            raise TimeoutError("Simulated network timeout")
        return {"status": "recovered_successfully", "attempts": self.call_count}


class AlwaysFailingMockTool(BaseTool):
    """Tool that always fails with a transient network error."""

    name = "mock.always_failing_tool"
    description = "Always failing tool"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyMockArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        raise ConnectionError("Network connection reset")


class MockEdgeTool(BaseTool):
    """Alternative tool for testing strategy switching."""

    name = "browser.edge"
    description = "Mock Edge browser"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = EmptyMockArgs

    async def execute(self, context: ExecutionContext, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        return {"browser": "edge", "opened": True}


@pytest.fixture
def classifier() -> FailureClassifier:
    return FailureClassifier()


@pytest.fixture
def policy_table() -> RecoveryPolicyTable:
    return RecoveryPolicyTable(
        max_attempts=3,
        base_backoff_seconds=0.01,
        max_backoff_seconds=0.1,
        known_alternatives={"browser.chrome": "browser.edge"},
    )


from mj.security.models import ToolPolicy
from mj.security.risk import DEFAULT_TOOL_POLICIES


@pytest.fixture
def recovery_registry() -> ToolRegistry:
    DEFAULT_TOOL_POLICIES["mock.flaky_tool"] = ToolPolicy(
        tool_name="mock.flaky_tool",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Mock flaky tool",
    )
    DEFAULT_TOOL_POLICIES["mock.always_failing_tool"] = ToolPolicy(
        tool_name="mock.always_failing_tool",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Mock always failing tool",
    )
    DEFAULT_TOOL_POLICIES["browser.edge"] = ToolPolicy(
        tool_name="browser.edge",
        risk_level=RiskLevel.LOW,
        side_effect=SideEffectType.NO_SIDE_EFFECT,
        description="Mock edge tool",
    )
    reg = ToolRegistry()
    reg.register(FlakyMockTool())
    reg.register(AlwaysFailingMockTool())
    reg.register(MockEdgeTool())
    return reg


@pytest.fixture
def recovery_engine(
    classifier: FailureClassifier,
    policy_table: RecoveryPolicyTable,
    recovery_registry: ToolRegistry,
) -> RecoveryEngine:
    guard = RecoveryGuard(registry=recovery_registry)
    return RecoveryEngine(
        classifier=classifier,
        policy_table=policy_table,
        guard=guard,
        registry=recovery_registry,
    )


# ==========================================
# 1. Failure Classification
# ==========================================


def test_failure_classification_categories(classifier: FailureClassifier):
    """FailureClassifier maps error codes and verification states deterministically."""
    # 1. Timeout
    assert classifier.classify(error_code="TOOL_TIMEOUT") == FailureClass.TIMEOUT
    assert classifier.classify(error_message="Operation timed out after 30s") == FailureClass.TIMEOUT

    # 2. Invalid Argument
    assert classifier.classify(error_code="TOOL_ARGUMENT_INVALID") == FailureClass.INVALID_ARGUMENT
    assert (
        classifier.classify(error_message="Folder name contains invalid character: <") == FailureClass.INVALID_ARGUMENT
    )

    # 3. Permission
    assert classifier.classify(error_code="PERMISSION_DENIED") == FailureClass.PERMISSION
    assert classifier.classify(error_message="Execution unauthorized by policy") == FailureClass.PERMISSION

    # 4. Not Found
    assert classifier.classify(error_code="TOOL_NOT_FOUND") == FailureClass.NOT_FOUND

    # 5. Authentication
    assert classifier.classify(error_code="AUTH_401") == FailureClass.AUTHENTICATION

    # 6. Network
    assert classifier.classify(error_code="NETWORK_ERROR") == FailureClass.NETWORK

    # 7. Ambiguity
    assert classifier.classify(error_code="USER_AMBIGUITY") == FailureClass.USER_AMBIGUITY

    # 8. Verification Failed
    v_fail = VerificationResult(
        status=VerificationStatus.FAILED,
        verified=True,
        evidence="Directory not found",
        expected="Directory exists",
        actual="Missing",
    )
    assert classifier.classify(verification=v_fail) == FailureClass.VERIFICATION_FAILED


# ==========================================
# 2. Exponential Backoff & Retry Limit Policy
# ==========================================


def test_retry_policy_exponential_backoff(policy_table: RecoveryPolicyTable):
    """Backoff delay scales exponentially up to max_attempts."""
    # Attempt 1: 0.01 * 2^0 = 0.01
    d1 = policy_table.evaluate(FailureClass.TIMEOUT, attempt_number=1, tool_name="sys.tool")
    assert d1.strategy == RecoveryStrategy.RETRY
    assert d1.retry_allowed is True
    assert d1.backoff_seconds == 0.01

    # Attempt 2: 0.01 * 2^1 = 0.02
    d2 = policy_table.evaluate(FailureClass.TIMEOUT, attempt_number=2, tool_name="sys.tool")
    assert d2.strategy == RecoveryStrategy.RETRY
    assert d2.backoff_seconds == 0.02

    # Attempt 3: Hard limit reached -> ABORT
    d3 = policy_table.evaluate(FailureClass.TIMEOUT, attempt_number=3, tool_name="sys.tool")
    assert d3.strategy == RecoveryStrategy.ABORT
    assert d3.abort is True


# ==========================================
# 3. Alternative Tool Strategy
# ==========================================


def test_alternative_tool_selection(policy_table: RecoveryPolicyTable):
    """When a primary tool is NOT_FOUND, policy table selects registered alternative."""
    decision = policy_table.evaluate(
        failure_class=FailureClass.NOT_FOUND,
        attempt_number=1,
        tool_name="browser.chrome",
    )

    assert decision.strategy == RecoveryStrategy.ALTERNATIVE
    assert decision.alternative_tool == "browser.edge"


def test_unregistered_alternative_aborts(policy_table: RecoveryPolicyTable):
    """When tool is NOT_FOUND with no known alternative, policy aborts safely."""
    decision = policy_table.evaluate(
        failure_class=FailureClass.NOT_FOUND,
        attempt_number=1,
        tool_name="unknown.unregistered_tool",
    )

    assert decision.strategy == RecoveryStrategy.ABORT
    assert decision.abort is True


# ==========================================
# 4. Security Non-Bypass & Guard Invariants
# ==========================================


def test_permission_denied_never_retries(policy_table: RecoveryPolicyTable, recovery_engine: RecoveryEngine):
    """Permission denied actions are strictly aborted and cannot be auto-retried."""
    decision = policy_table.evaluate(
        failure_class=FailureClass.PERMISSION,
        attempt_number=1,
        tool_name="system.delete_folder",
    )

    assert decision.strategy == RecoveryStrategy.ABORT
    assert decision.retry_allowed is False


def test_repeated_failure_fingerprint_guard(recovery_engine: RecoveryEngine):
    """Repeated identical failures trigger the guard to prevent infinite loops."""
    call = ToolCall(call_id="c1", tool_name="mock.always_failing_tool", arguments={})
    res = ToolResult(
        call_id="c1",
        tool_name="mock.always_failing_tool",
        success=False,
        error=DomainError(code="NETWORK_ERROR", message="Network reset"),
    )
    step = TaskStep(step_id="s1", task_id="t1", sequence=0, description="Network step", tool_call=call, tool_result=res)

    # Simulate history with 2 identical past failures
    rec_id = "rec_test_loop"
    fp = "mock.always_failing_tool:NETWORK:NETWORK_ERROR"
    recovery_engine.history.record_fingerprint(rec_id, fp)
    recovery_engine.history.record_fingerprint(rec_id, fp)

    plan = recovery_engine.plan_recovery(
        step=step,
        tool_result=res,
        attempt_number=1,
        recovery_id=rec_id,
    )

    # Guard forces ABORT due to repeated identical failure
    assert plan.strategy == RecoveryStrategy.ABORT
    assert "Guard rejection" in plan.reason


def test_ambiguity_and_invalid_args_ask_user(policy_table: RecoveryPolicyTable):
    """User ambiguity and invalid arguments escalate to ASK_USER strategy."""
    d_ambig = policy_table.evaluate(FailureClass.USER_AMBIGUITY, 1, "system.close_app")
    assert d_ambig.strategy == RecoveryStrategy.ASK_USER
    assert d_ambig.ask_user is True

    d_invalid = policy_table.evaluate(FailureClass.INVALID_ARGUMENT, 1, "system.create_folder")
    assert d_invalid.strategy == RecoveryStrategy.ASK_USER
    assert d_invalid.ask_user is True


# ==========================================
# 5. Full End-to-End Recovery Pipeline Integration
# ==========================================


@pytest.mark.asyncio
async def test_recovery_engine_recovers_flaky_tool(
    recovery_engine: RecoveryEngine,
    recovery_registry: ToolRegistry,
):
    """RecoveryEngine retries flaky tool on attempt 1 failure, and succeeds on attempt 2."""
    flaky_tool = FlakyMockTool()
    recovery_registry.register(flaky_tool)

    dispatcher = ToolDispatcher(registry=recovery_registry)
    perm_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=perm_engine, registry=recovery_registry)
    observer = SystemObserver()
    evaluator = ResultEvaluator()
    verification_engine = VerificationEngine(observer=observer, evaluator=evaluator)

    events_captured = []

    async def listener(evt):
        events_captured.append(evt)

    register_execution_listener(listener)
    try:
        call = ToolCall(
            call_id="c_flaky", tool_name="mock.flaky_tool", arguments={}, task_id="task_rec", step_id="step_rec"
        )
        step = TaskStep(
            step_id="step_rec",
            task_id="task_rec",
            sequence=0,
            description="Flaky step",
            tool_call=call,
            status=TaskStepStatus.FAILED,
        )

        # Initial execution fails
        perm_dec = PermissionDecision(
            decision=PermissionDecisionType.ALLOW,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
            policy_id="test_allow",
            reason="Allowed",
        )
        await orchestrator.execute_step(step, perm_dec)
        assert step.tool_result.status in {ToolStatus.FAILED, ToolStatus.TIMEOUT}

        # Run recovery
        evaluated = await recovery_engine.recover_step(
            step=step,
            orchestrator=orchestrator,
            permission_engine=perm_engine,
            verification_engine=verification_engine,
            max_attempts=3,
        )

        assert evaluated.outcome == EvaluationOutcome.SUCCESS
        assert step.tool_result.status == ToolStatus.SUCCESS
        assert flaky_tool.call_count == 2  # Proves exactly 1 retry occurred

        # Verify WebSocket recovery events emitted
        assert any(e["type"] == "RECOVERY_STARTED" for e in events_captured)
        assert any(e["type"] == "RECOVERY_ATTEMPT" for e in events_captured)
        assert any(e["type"] == "RECOVERY_SUCCEEDED" for e in events_captured)
    finally:
        unregister_execution_listener(listener)


@pytest.mark.asyncio
async def test_recovery_engine_aborts_after_max_attempts(
    recovery_engine: RecoveryEngine,
    recovery_registry: ToolRegistry,
):
    """Always-failing tool is retried up to max_attempts (3) then safely aborted."""
    dispatcher = ToolDispatcher(registry=recovery_registry)
    perm_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=perm_engine, registry=recovery_registry)
    verification_engine = VerificationEngine(observer=SystemObserver(), evaluator=ResultEvaluator())

    call = ToolCall(
        call_id="c_fail", tool_name="mock.always_failing_tool", arguments={}, task_id="task_fail", step_id="step_fail"
    )
    step = TaskStep(
        step_id="step_fail",
        task_id="task_fail",
        sequence=0,
        description="Failing step",
        tool_call=call,
        status=TaskStepStatus.FAILED,
    )

    evaluated = await recovery_engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=perm_engine,
        verification_engine=verification_engine,
        max_attempts=3,
    )

    assert evaluated.outcome == EvaluationOutcome.FAILED
    assert evaluated.verified is False
    assert "exhausted" in evaluated.summary.lower() or "aborted" in evaluated.summary.lower()


# ==========================================
# 6. The guard must judge the decision that actually runs
# ==========================================
#
# `recover_step` used to hand the guard the DiagnosisResult rather than the recovery decision.
# The guard read `recommended_strategy` off it - ALTERNATIVE, which every NOT_FOUND diagnosis
# recommends - and then asked that same object for `alternative_tool`, a field a DiagnosisResult
# never has. So every NOT_FOUND recovery was rejected with:
#
#     Recovery aborted: Guard rejection: Alternative tool 'None' is not registered in ToolRegistry.
#
# The real alternative was sitting on the recovery context the whole time, and the strategy
# reads it from there. So ordinary commands failed with a nonsense complaint about a tool that
# was never named, and the actual failure disappeared behind it.


async def _recover_a_missing_tool(recovery_engine, recovery_registry, tool_name: str):
    """Drive recover_step for a tool that reported NOT_FOUND, and return the outcome."""
    dispatcher = ToolDispatcher(registry=recovery_registry)
    perm_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(dispatcher=dispatcher, permission_engine=perm_engine, registry=recovery_registry)
    verification_engine = VerificationEngine(observer=SystemObserver(), evaluator=ResultEvaluator())

    call = ToolCall(call_id="c_nf", tool_name=tool_name, arguments={}, task_id="task_nf", step_id="step_nf")
    result = ToolResult(
        call_id="c_nf",
        tool_name=tool_name,
        success=False,
        error=DomainError(code="TOOL_NOT_FOUND", message="not found"),
    )
    step = TaskStep(
        step_id="step_nf",
        task_id="task_nf",
        sequence=0,
        description="Missing step",
        tool_call=call,
        tool_result=result,
        status=TaskStepStatus.FAILED,
    )

    return await recovery_engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=perm_engine,
        verification_engine=verification_engine,
        max_attempts=3,
    )


@pytest.mark.asyncio
async def test_a_missing_tool_recovers_through_its_registered_alternative(
    recovery_engine: RecoveryEngine,
    recovery_registry: ToolRegistry,
):
    """browser.chrome has browser.edge registered as its alternative, so that path must work.

    Both halves are already true in the fixtures: `known_alternatives` maps one to the other and
    the registry holds browser.edge. Before the fix this aborted at the guard without trying.
    """
    evaluated = await _recover_a_missing_tool(recovery_engine, recovery_registry, "browser.chrome")

    assert "Alternative tool 'None'" not in evaluated.summary
    assert "not registered in ToolRegistry" not in evaluated.summary
    assert "browser.edge" in evaluated.summary


@pytest.mark.asyncio
async def test_recovery_never_reports_a_missing_alternative_as_a_tool_called_None(
    recovery_engine: RecoveryEngine,
    recovery_registry: ToolRegistry,
):
    """No failure may ever be reported as an alternative tool literally named 'None'."""
    for tool_name in ("browser.chrome", "system.open_application", "mock.always_failing_tool"):
        evaluated = await _recover_a_missing_tool(recovery_engine, recovery_registry, tool_name)

        assert "Alternative tool 'None'" not in evaluated.summary, (
            f"{tool_name} was blamed on a tool named 'None', which was never proposed"
        )


@pytest.mark.asyncio
async def test_a_missing_tool_with_no_alternative_says_so_instead_of_guessing(
    recovery_engine: RecoveryEngine,
    recovery_registry: ToolRegistry,
):
    """With nothing registered to switch to, the honest outcome is an abort that explains itself.

    Two different problems used to report as one: "no alternative was chosen" and "the chosen
    alternative is not registered" both became a registry complaint, which sends you looking in
    the registry when the real answer is that there was nothing to switch to.
    """
    evaluated = await _recover_a_missing_tool(recovery_engine, recovery_registry, "system.open_application")

    assert "not registered in ToolRegistry" not in evaluated.summary
    # It must name the tool that actually failed. Letting the alternative-tool strategy run with
    # nothing to switch to produced a message about strategy mechanics - "the strategy was chosen
    # without naming an alternative tool" - which says nothing about system.open_application, and
    # so told the reader nothing about what went wrong.
    assert "system.open_application" in evaluated.summary
    assert "alternative-tool strategy" not in evaluated.summary


# The guard is also called from `plan_recovery`, which builds a real decision from the policy
# table. That path can still reach the alternative-tool branch with nothing to switch to, so the
# distinction between "nothing was proposed" and "what was proposed is not registered" is
# exercised here directly rather than only through recover_step - where the caller now steps over
# to ABORT before the guard ever sees it.


def test_the_guard_says_when_no_alternative_was_proposed(policy_table: RecoveryPolicyTable, recovery_registry: ToolRegistry):
    guard = RecoveryGuard(registry=recovery_registry)
    decision = RecoveryDecision(
        strategy=RecoveryStrategy.ALTERNATIVE,
        reason="tool missing",
        alternative_tool=None,
    )

    is_safe, reason = guard.validate_plan(
        decision=decision,
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="some.tool:NOT_FOUND:TOOL_NOT_FOUND",
        tool_name="some.tool",
        arguments={},
    )

    assert is_safe is False
    # Not a registry complaint: nothing was ever named, so the registry is not where the answer is.
    assert "not registered in ToolRegistry" not in reason
    assert "without naming an alternative tool" in reason


def test_the_guard_does_say_when_the_named_alternative_is_not_registered(
    policy_table: RecoveryPolicyTable,
    recovery_registry: ToolRegistry,
):
    guard = RecoveryGuard(registry=recovery_registry)
    decision = RecoveryDecision(
        strategy=RecoveryStrategy.ALTERNATIVE,
        reason="tool missing",
        alternative_tool="tool.that.does.not.exist",
    )

    is_safe, reason = guard.validate_plan(
        decision=decision,
        attempt_number=1,
        max_attempts=3,
        recent_fingerprints=[],
        current_fingerprint="some.tool:NOT_FOUND:TOOL_NOT_FOUND",
        tool_name="some.tool",
        arguments={},
    )

    assert is_safe is False
    assert "tool.that.does.not.exist" in reason
    assert "not registered in ToolRegistry" in reason
