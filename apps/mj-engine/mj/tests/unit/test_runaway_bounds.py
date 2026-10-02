"""A test run must not write into the live session log, and one request cannot run tools forever.

Two separate bounds, both about a runaway being invisible rather than about correctness:

1. `SESSION_LOG_PATH` defaults to a working-directory-relative path, and the engine is normally started
   from the repository root - which is also how CI invokes pytest. So every test run appended to the real
   `logs/session.log`. That file reached 828 MB of fixture traffic, and the cost was not disk space: it
   destroyed the evidence of a live incident, because a runaway turn's log entries were overwritten by the
   next test run before anyone looked for them.

2. `AGENT_MAX_ITERATIONS` counts planned steps. It does not count tools run. A failed step can be
   re-executed by self-healing up to `AGENT_MAX_RECOVERY_LOOPS` times, and none of those increments the
   iteration counter - so a request documented as bounded at 10 could run 40 tools. To a user watching
   Chrome open again and again, that reads as unstoppable.
"""

import pytest

from mj.agent.models import AgentState
from mj.core.config import Settings
from mj.execution.models import ExecutionContext

# ==========================================
# 1. The test suite stays out of the live log
# ==========================================


def test_a_test_does_not_log_to_the_default_session_log_path() -> None:
    """The default path is relative, and the repo root is a working directory the engine really uses."""
    settings = Settings(APP_ENV="test")

    assert settings.SESSION_LOG_PATH != "logs/session.log"
    assert "mj-test-session.log" in settings.SESSION_LOG_PATH


def test_production_still_logs_where_it_always_did() -> None:
    """Only the default is redirected. An operator watching the real log must keep seeing it."""
    settings = Settings(APP_ENV="development")

    assert settings.SESSION_LOG_PATH == "logs/session.log"


def test_a_test_asking_for_a_specific_path_still_gets_it() -> None:
    """Isolation must not become a way to silence logging that a test is actually relying on."""
    settings = Settings(APP_ENV="test", SESSION_LOG_PATH="somewhere/else.log")

    assert settings.SESSION_LOG_PATH == "somewhere/else.log"


def test_the_log_is_isolated_even_when_env_file_says_development() -> None:
    """This machine's .env sets APP_ENV=development, which is how the leak survived unnoticed.

    Without this, a developer running pytest locally gets their real log overwritten and never finds
    out, because the redirect only fires when APP_ENV=test actually wins over the .env value.
    """
    import os

    previous = os.environ.get("APP_ENV")
    os.environ["APP_ENV"] = "test"
    try:
        settings = Settings(_env_file=None)
    finally:
        if previous is None:
            os.environ.pop("APP_ENV", None)
        else:
            os.environ["APP_ENV"] = previous

    assert settings.SESSION_LOG_PATH != "logs/session.log"


# ==========================================
# 2. One request has a hard budget of tool executions
# ==========================================


def test_the_budget_counts_actual_executions_and_refuses_when_spent() -> None:
    context = ExecutionContext(max_tool_executions=3)

    assert [context.claim_tool_execution() for _ in range(5)] == [True, True, True, False, False]
    assert context.tool_executions == 3


def test_the_budget_is_shared_by_every_execution_path() -> None:
    """Self-healing re-executes a failed step; that must draw from the same budget, not a new one.

    Two separate contexts would mean the loop's budget and self-healing's never meet, which is how a
    request could execute 10 steps plus 30 re-executions while every counter read zero.
    """
    loop_context = ExecutionContext(max_tool_executions=4)

    loop_context.claim_tool_execution()
    loop_context.claim_tool_execution()

    # The self-healing path is handed the same ExecutionContext (as `exec_context` on RecoveryContext),
    # so its executions land in the same tally rather than a parallel one.
    loop_context.claim_tool_execution()
    loop_context.claim_tool_execution()

    assert loop_context.tool_executions == 4
    assert loop_context.claim_tool_execution() is False


def test_the_iteration_bound_alone_does_not_bound_tool_executions() -> None:
    """State the gap this closes, so it is not quietly reintroduced.

    `max_iterations` counts planned steps. Nothing about it mentions re-executions, which is precisely
    why it could not be relied on as the bound on how many tools a request runs.
    """
    state = AgentState(agent_run_id="r", session_id="s", max_iterations=10)

    for _ in range(10):
        state.iteration += 1

    assert state.iteration <= state.max_iterations

    # Each of those steps may still have been re-executed by self-healing, which this does not see.
    context = ExecutionContext()
    re_executions = 10 * 3
    assert context.tool_executions == 0
    assert re_executions > state.max_iterations

    # The budget is what actually bounds the number of tools a request can run.
    context = ExecutionContext(max_tool_executions=25)
    assert sum(context.claim_tool_execution() for _ in range(30)) == 25


def test_a_budget_of_zero_is_impossible_by_construction() -> None:
    """A cap that can be configured down to zero would silently disable every tool for a request."""
    with pytest.raises(Exception):
        ExecutionContext(max_tool_executions=0)


# ==========================================
# 3. The bound is actually enforced, not merely available
# ==========================================
#
# The tests above check the counter behaves. They do not check anything calls it - a budget nothing
# reads is the same as no budget, and a test asserting on the counter alone would pass against code
# where the loop and self-healing both ignored it. These drive the real paths.


@pytest.mark.asyncio
async def test_self_healing_refuses_to_run_when_the_requests_budget_is_spent() -> None:
    """A recovery attempt must draw from the request's budget, not from a fresh allowance.

    This is the path that made the runaway feel unstoppable: every failed step could be re-executed,
    and those re-executions were invisible to `AGENT_MAX_ITERATIONS`.
    """
    from mj.domain.common import DomainError
    from mj.domain.enums import TaskStepStatus
    from mj.domain.task import TaskStep
    from mj.domain.tool import ToolCall, ToolResult
    from mj.execution import ActionOrchestrator, ToolDispatcher
    from mj.recovery import FailureClassifier, RecoveryEngine, RecoveryGuard, RecoveryPolicyTable
    from mj.security.evaluator import PermissionEngine
    from mj.tools.registry import ToolRegistry
    from mj.verification.engine import VerificationEngine
    from mj.verification.evaluator import ResultEvaluator
    from mj.verification.observer import SystemObserver

    registry = ToolRegistry()
    policy_table = RecoveryPolicyTable(
        max_attempts=3, base_backoff_seconds=0.0, max_backoff_seconds=0.0, known_alternatives={}
    )
    engine = RecoveryEngine(
        classifier=FailureClassifier(),
        policy_table=policy_table,
        guard=RecoveryGuard(registry=registry),
        registry=registry,
    )

    # The loop has already used the whole budget on this request.
    exhausted = ExecutionContext(max_tool_executions=2)
    assert exhausted.claim_tool_execution()
    assert exhausted.claim_tool_execution()
    assert not exhausted.claim_tool_execution()

    permission_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(
        dispatcher=ToolDispatcher(registry=registry), permission_engine=permission_engine, registry=registry
    )
    verification_engine = VerificationEngine(observer=SystemObserver(), evaluator=ResultEvaluator())

    call = ToolCall(call_id="c1", tool_name="mock.always_failing_tool", arguments={}, task_id="t1", step_id="s1")
    result = ToolResult(
        call_id="c1",
        tool_name="mock.always_failing_tool",
        success=False,
        error=DomainError(code="NETWORK_ERROR", message="Network reset"),
    )
    step = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="failing",
        tool_call=call,
        tool_result=result,
        status=TaskStepStatus.FAILED,
    )

    outcome = await engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=permission_engine,
        verification_engine=verification_engine,
        max_attempts=3,
        context=exhausted,
    )

    assert "going in circles" in outcome.summary.lower(), outcome.summary
    assert exhausted.tool_executions == 2, "self-healing ran a tool on an exhausted request"


@pytest.mark.asyncio
async def test_self_healing_draws_from_the_same_budget_the_loop_filled() -> None:
    """One request, one budget: what the loop spends, self-healing cannot spend again."""
    from mj.domain.common import DomainError
    from mj.domain.enums import TaskStepStatus
    from mj.domain.task import TaskStep
    from mj.domain.tool import ToolCall, ToolResult
    from mj.execution import ActionOrchestrator, ToolDispatcher
    from mj.recovery import FailureClassifier, RecoveryEngine, RecoveryGuard, RecoveryPolicyTable
    from mj.security.evaluator import PermissionEngine
    from mj.tools.registry import ToolRegistry
    from mj.verification.engine import VerificationEngine
    from mj.verification.evaluator import ResultEvaluator
    from mj.verification.observer import SystemObserver

    registry = ToolRegistry()
    engine = RecoveryEngine(
        classifier=FailureClassifier(),
        policy_table=RecoveryPolicyTable(
            max_attempts=3, base_backoff_seconds=0.0, max_backoff_seconds=0.0, known_alternatives={}
        ),
        guard=RecoveryGuard(registry=registry),
        registry=registry,
    )

    shared = ExecutionContext(max_tool_executions=2)
    shared.claim_tool_execution()  # the agent loop's one execution for this request

    permission_engine = PermissionEngine()
    orchestrator = ActionOrchestrator(
        dispatcher=ToolDispatcher(registry=registry), permission_engine=permission_engine, registry=registry
    )
    verification_engine = VerificationEngine(observer=SystemObserver(), evaluator=ResultEvaluator())

    call = ToolCall(call_id="c1", tool_name="mock.always_failing_tool", arguments={}, task_id="t1", step_id="s1")
    result = ToolResult(
        call_id="c1",
        tool_name="mock.always_failing_tool",
        success=False,
        error=DomainError(code="NETWORK_ERROR", message="Network reset"),
    )
    step = TaskStep(
        step_id="s1",
        task_id="t1",
        sequence=0,
        description="failing",
        tool_call=call,
        tool_result=result,
        status=TaskStepStatus.FAILED,
    )

    await engine.recover_step(
        step=step,
        orchestrator=orchestrator,
        permission_engine=permission_engine,
        verification_engine=verification_engine,
        max_attempts=3,
        context=shared,
    )

    # One for the loop, and no more than the budget in total - not one loop run plus a fresh set.
    assert shared.tool_executions <= shared.max_tool_executions