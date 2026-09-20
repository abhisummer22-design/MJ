"""system.power_control: what it accepts, what it makes the user confirm, and what it asks the PC to do.

Nothing here can touch the machine running the tests. The service is given a fake backend, the Windows backend a
fake command runner and fake lock/sleep calls, so no shutdown, lock or sleep is ever really issued.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from mj.agent import AgentStatus
from mj.agent.planner import PlannedStep
from mj.confirmation.models import ConfirmationItem
from mj.core.config import Settings
from mj.domain.enums import ConfirmationStatus, RiskLevel
from mj.execution import ExecutionContext
from mj.execution.errors import ToolExecutionFailedError
from mj.persistence.database import DatabaseManager
from mj.security.confirmation import validate_confirmation_binding
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput, UserSecurityPolicy
from mj.security.risk import assess_tool_risk
from mj.tests.unit.test_confirmation_flow import Rig, database  # noqa: F401 - registers the `db` fixture
from mj.tools.system.commands import CommandError, CommandResult
from mj.tools.system.power.models import PowerAction, PowerControlArgs, normalize_power_action, power_confirmation_tier
from mj.tools.system.power.service import (
    DEFAULT_DELAY_SECONDS,
    PowerActionBlockedError,
    PowerActionError,
    PowerService,
    WindowsPowerBackend,
)
from mj.tools.system.power_control import PowerControlTool

TOOL = "system.power_control"
CONTEXT = ExecutionContext(request_id="r", session_id="s")


class FakePowerBackend:
    """Records what it was asked to do instead of doing it."""

    def __init__(self, *, pending_shutdown: bool = False, blocked: str | None = None) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.pending_shutdown = pending_shutdown
        self.blocked = blocked

    async def ensure_available(self) -> None:
        if self.blocked:
            raise PowerActionBlockedError(self.blocked)

    async def lock(self) -> None:
        self.calls.append(("lock",))

    async def sleep(self) -> None:
        self.calls.append(("sleep",))

    async def hibernate(self) -> None:
        self.calls.append(("hibernate",))

    async def sign_out(self) -> None:
        self.calls.append(("sign_out",))

    async def restart(self, delay_seconds: int) -> None:
        self.calls.append(("restart", delay_seconds))

    async def shutdown(self, delay_seconds: int) -> None:
        self.calls.append(("shutdown", delay_seconds))

    async def cancel_pending(self) -> bool:
        self.calls.append(("cancel",))
        had, self.pending_shutdown = self.pending_shutdown, False
        return had


def decide(arguments: dict[str, Any] | None, policy: UserSecurityPolicy | None = None):
    return PermissionEngine().evaluate(
        PermissionEvaluationInput(tool_name=TOOL, target="system_target", action_arguments=arguments or {}, user_policy=policy)
    )


# ==========================================
# What the tool accepts
# ==========================================


@pytest.mark.parametrize(
    ("spoken", "action"),
    [
        ("reboot", PowerAction.RESTART),
        ("Shut Down", PowerAction.SHUTDOWN),
        ("power-off", PowerAction.SHUTDOWN),
        ("log off", PowerAction.SIGN_OUT),
        ("logout", PowerAction.SIGN_OUT),
        ("lock screen", PowerAction.LOCK),
        ("suspend", PowerAction.SLEEP),
        ("abort shutdown", PowerAction.CANCEL),
        ("  SLEEP ", PowerAction.SLEEP),
    ],
)
def test_other_ways_of_saying_an_action_are_understood(spoken: str, action: PowerAction):
    assert normalize_power_action(spoken) == action
    assert PowerControlArgs.model_validate({"action": spoken}).action == action


@pytest.mark.parametrize("arguments", [{}, {"action": "format_c"}, {"action": ""}, {"action": None}, {"action": 5}])
def test_an_action_that_is_missing_or_unknown_is_invalid(arguments: dict[str, Any]):
    with pytest.raises(ValidationError):
        PowerControlArgs.model_validate(arguments)


@pytest.mark.parametrize("delay", [-1, 301])
def test_the_delay_is_bounded(delay: int):
    with pytest.raises(ValidationError):
        PowerControlArgs.model_validate({"action": "shutdown", "delay_seconds": delay})


# ==========================================
# What has to be confirmed
# ==========================================


@pytest.mark.parametrize(
    ("action", "tier"),
    [
        ("lock", "none"),
        ("cancel", "none"),
        ("sleep", "suspend"),
        ("hibernate", "suspend"),
        ("shutdown", "confirm"),
        ("restart", "confirm"),
        ("sign_out", "confirm"),
    ],
)
def test_the_confirmation_tier_of_each_action(action: str, tier: str):
    assert power_confirmation_tier({"action": action}) == tier
    assert power_confirmation_tier({"action": PowerAction(action)}) == tier


@pytest.mark.parametrize("arguments", [None, {}, {"action": None}, {"action": ""}, {"action": "poweroff-now"}, {"action": 7}])
def test_an_action_that_is_not_recognised_counts_as_the_most_serious(arguments: dict[str, Any] | None):
    """The tool may later understand a spelling the security check did not, so not knowing means asking."""
    assert power_confirmation_tier(arguments) == "confirm"


@pytest.mark.parametrize("spoken", ["reboot", "power off", "Shut Down", "log off", "signout", "turn_off"])
def test_every_spelling_of_a_serious_action_is_confirmed(spoken: str):
    assert decide({"action": spoken}).decision == PermissionDecisionType.REQUIRE_CONFIRMATION


def test_locking_and_cancelling_need_no_confirmation():
    for action in ("lock", "cancel"):
        decision = decide({"action": action})
        assert decision.decision == PermissionDecisionType.ALLOW, action
        assert decision.risk_level == RiskLevel.LOW


def test_sleeping_needs_no_confirmation_but_is_not_treated_as_harmless():
    for action in ("sleep", "hibernate"):
        decision = decide({"action": action})
        assert decision.decision == PermissionDecisionType.ALLOW, action
        assert decision.risk_level == RiskLevel.MEDIUM


@pytest.mark.parametrize("action", ["shutdown", "restart", "sign_out"])
def test_shutting_down_restarting_and_signing_out_need_the_users_confirmation(action: str):
    decision = decide({"action": action})

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH


def test_a_call_with_no_action_at_all_is_confirmed_rather_than_waved_through():
    assert decide({}).decision == PermissionDecisionType.REQUIRE_CONFIRMATION


def test_a_user_who_denies_destructive_actions_cannot_have_the_pc_shut_down():
    policy = UserSecurityPolicy(deny_destructive_actions=True)

    assert decide({"action": "shutdown"}, policy).decision == PermissionDecisionType.DENY
    assert decide({"action": "lock"}, policy).decision == PermissionDecisionType.ALLOW


def test_the_risk_of_the_tool_is_worked_out_from_its_action():
    risk, _, policy = assess_tool_risk(TOOL, arguments={"action": "restart"})
    assert risk == RiskLevel.HIGH and policy is not None and policy.confirmation_required

    risk, _, policy = assess_tool_risk(TOOL, arguments={"action": "lock"})
    assert risk == RiskLevel.LOW and policy is not None and not policy.confirmation_required


# ==========================================
# An approval covers exactly what was asked
# ==========================================


def approval_for(arguments: dict[str, Any], **changes: Any) -> ConfirmationItem:
    fields: dict[str, Any] = {
        "confirmation_id": "conf_1",
        "task_id": "task_1",
        "step_id": "step_1",
        "tool_name": TOOL,
        "title": "Confirm action",
        "description": "The user asked for this",
        "target": "system_target",
        "arguments_summary": arguments,
        "status": ConfirmationStatus.APPROVED,
        "expires_at": datetime.now(UTC) + timedelta(minutes=5),
    }
    return ConfirmationItem(**{**fields, **changes})


def request_for(arguments: dict[str, Any]) -> PermissionEvaluationInput:
    return PermissionEvaluationInput(
        tool_name=TOOL, target="system_target", action_arguments=arguments, task_id="task_1", step_id="step_1"
    )


def test_an_approval_for_a_restart_is_honoured_for_that_restart():
    ok, reason = validate_confirmation_binding(approval_for({"action": "restart"}), request_for({"action": "restart"}))

    assert ok, reason


def test_an_approval_for_a_restart_cannot_be_used_to_shut_down():
    ok, reason = validate_confirmation_binding(approval_for({"action": "restart"}), request_for({"action": "shutdown"}))

    assert not ok
    assert "restart" in reason and "shutdown" in reason


def test_an_approval_that_does_not_say_what_it_was_for_is_not_honoured():
    ok, _ = validate_confirmation_binding(approval_for({}), request_for({"action": "shutdown"}))

    assert not ok


def test_the_engine_refuses_a_replayed_approval_and_accepts_the_right_one():
    engine = PermissionEngine()

    wrong = engine.evaluate(request_for({"action": "shutdown"}).model_copy(update={"existing_confirmation": approval_for({"action": "restart"})}))
    right = engine.evaluate(request_for({"action": "shutdown"}).model_copy(update={"existing_confirmation": approval_for({"action": "shutdown"})}))

    assert wrong.decision == PermissionDecisionType.DENY
    assert right.decision == PermissionDecisionType.ALLOW


# ==========================================
# What the service asks the PC to do
# ==========================================


async def run(action: str, backend: FakePowerBackend, delay: int | None = None, **service_options: Any):
    service = PowerService(backend, sleep_settle_seconds=0.0, **service_options)
    return await service.execute(PowerAction(action), delay)


@pytest.mark.asyncio
async def test_locking_locks_at_once():
    backend = FakePowerBackend()

    result = await run("lock", backend)

    assert backend.calls == [("lock",)]
    assert result.status == "COMPLETED"


@pytest.mark.asyncio
async def test_signing_out_and_hibernating_happen_at_once_so_a_failure_can_be_reported():
    backend = FakePowerBackend()

    signed_out = await run("sign_out", backend)
    hibernated = await run("hibernate", backend)

    assert backend.calls == [("sign_out",), ("hibernate",)]
    assert signed_out.status == hibernated.status == "COMPLETED"


@pytest.mark.asyncio
async def test_shutdown_and_restart_count_down_for_the_default_time_unless_told_otherwise():
    backend = FakePowerBackend()

    shutdown = await run("shutdown", backend)
    restart = await run("restart", backend, delay=40)

    assert backend.calls == [("shutdown", DEFAULT_DELAY_SECONDS), ("restart", 40)]
    assert shutdown.status == "SCHEDULED" and shutdown.delay_seconds == DEFAULT_DELAY_SECONDS
    assert "cancel" in shutdown.message.lower()
    assert restart.delay_seconds == 40


@pytest.mark.asyncio
async def test_sleep_is_scheduled_so_the_reply_can_be_delivered_first_and_then_it_happens():
    backend = FakePowerBackend()

    result = await run("sleep", backend)

    assert result.status == "SCHEDULED"
    assert backend.calls == []  # not yet: the tool has only promised it
    await asyncio.sleep(0.05)
    assert backend.calls == [("sleep",)]


@pytest.mark.asyncio
async def test_cancel_stops_a_sleep_that_has_not_happened_yet():
    backend = FakePowerBackend()
    service = PowerService(backend, sleep_settle_seconds=0.2)

    await service.execute(PowerAction.SLEEP)
    result = await service.execute(PowerAction.CANCEL)
    await asyncio.sleep(0.35)

    assert result.status == "COMPLETED"
    assert ("sleep",) not in backend.calls


@pytest.mark.asyncio
async def test_cancel_stops_a_shutdown_that_is_counting_down():
    backend = FakePowerBackend(pending_shutdown=True)

    result = await run("cancel", backend)

    assert result.status == "COMPLETED"
    assert backend.calls == [("cancel",)]


@pytest.mark.asyncio
async def test_cancel_with_nothing_to_cancel_says_so():
    result = await run("cancel", FakePowerBackend())

    assert result.status == "NOTHING_TO_CANCEL"


@pytest.mark.asyncio
async def test_a_dry_run_does_nothing():
    backend = FakePowerBackend()

    result = await PowerService(backend).execute(PowerAction.SHUTDOWN, dry_run=True)

    assert result.status == "DRY_RUN"
    assert backend.calls == []


@pytest.mark.asyncio
async def test_a_backend_that_is_not_available_stops_the_action_before_anything_is_scheduled():
    backend = FakePowerBackend(blocked="not here")
    service = PowerService(backend, sleep_settle_seconds=0.0)

    for action in ("lock", "sleep", "shutdown"):
        with pytest.raises(PowerActionBlockedError):
            await service.execute(PowerAction(action))
    await asyncio.sleep(0.05)
    assert backend.calls == []


# ==========================================
# The Windows backend: exact commands, and the guard
# ==========================================


class RecordingRunner:
    def __init__(self, result: CommandResult | Exception | None = None) -> None:
        self.commands: list[list[str]] = []
        self.result = result if result is not None else CommandResult(0, "", "")

    async def __call__(self, args: list[str], *, timeout: float) -> CommandResult:
        self.commands.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch):
    """Settings as they are when the app really runs, so the backend is allowed to act (on fakes only)."""
    monkeypatch.setattr("mj.tools.system.power.service.get_settings", lambda: Settings(_env_file=None, APP_ENV="development"))


def windows_backend(runner: RecordingRunner, calls: list[str] | None = None) -> WindowsPowerBackend:
    log = calls if calls is not None else []
    return WindowsPowerBackend(
        runner=runner,
        lock_workstation=lambda: log.append("lock") or True,
        suspend=lambda hibernate: log.append(f"suspend(hibernate={hibernate})") or True,
    )


@pytest.mark.asyncio
async def test_the_windows_backend_uses_the_right_shutdown_commands(development):
    runner = RecordingRunner()
    backend = windows_backend(runner)

    await backend.shutdown(15)
    await backend.restart(30)
    await backend.hibernate()
    await backend.sign_out()
    await backend.cancel_pending()

    assert [c[:-2] if "/c" in c else c for c in runner.commands] == [
        ["shutdown.exe", "/s", "/t", "15"],
        ["shutdown.exe", "/r", "/t", "30"],
        ["shutdown.exe", "/h"],
        ["shutdown.exe", "/l"],
        ["shutdown.exe", "/a"],
    ]
    assert all("/f" not in c for c in runner.commands), "applications must never be forced closed"


@pytest.mark.asyncio
async def test_locking_and_sleeping_use_the_native_calls_not_a_program(development):
    runner, calls = RecordingRunner(), []
    backend = windows_backend(runner, calls)

    await backend.lock()
    await backend.sleep()

    assert calls == ["lock", "suspend(hibernate=False)"]
    assert runner.commands == []


@pytest.mark.asyncio
async def test_a_failing_command_is_reported_with_what_windows_said(development):
    backend = windows_backend(RecordingRunner(CommandResult(1, "", "Hibernation has not been enabled.\nmore")))

    with pytest.raises(PowerActionError, match="hibernate: Hibernation has not been enabled"):
        await backend.hibernate()


@pytest.mark.asyncio
async def test_a_missing_or_stuck_program_is_reported(development):
    backend = windows_backend(RecordingRunner(CommandError("'shutdown.exe' is not available on this PC")))

    with pytest.raises(PowerActionError, match="Could not shut down"):
        await backend.shutdown(15)


@pytest.mark.asyncio
async def test_cancelling_when_nothing_is_counting_down_is_not_an_error(development):
    assert await windows_backend(RecordingRunner(CommandResult(1116, "", "no shutdown in progress"))).cancel_pending() is False
    assert await windows_backend(RecordingRunner(CommandResult(0, "", ""))).cancel_pending() is True
    with pytest.raises(PowerActionError):
        await windows_backend(RecordingRunner(CommandResult(5, "", "Access is denied."))).cancel_pending()


@pytest.mark.asyncio
async def test_a_lock_that_windows_refuses_is_an_error(development):
    backend = WindowsPowerBackend(runner=RecordingRunner(), lock_workstation=lambda: False)

    with pytest.raises(PowerActionError, match="lock"):
        await backend.lock()


@pytest.mark.asyncio
async def test_the_real_backend_refuses_everything_in_the_test_environment():
    """The guard that keeps a stray call from ever shutting down the machine the tests run on."""
    runner, calls = RecordingRunner(), []
    backend = windows_backend(runner, calls)  # real settings here: APP_ENV is "test"

    for act in (backend.lock, backend.sleep, backend.hibernate, backend.sign_out, backend.cancel_pending):
        with pytest.raises(PowerActionBlockedError):
            await act()
    for act in (backend.shutdown, backend.restart):
        with pytest.raises(PowerActionBlockedError):
            await act(15)

    assert runner.commands == [] and calls == []


# ==========================================
# The tool
# ==========================================


@pytest.mark.asyncio
async def test_the_tool_reports_what_the_service_did():
    backend = FakePowerBackend()
    tool = PowerControlTool(PowerService(backend))

    result = await tool.execute(CONTEXT, PowerControlArgs.model_validate({"action": "reboot"}).model_dump())

    assert backend.calls == [("restart", DEFAULT_DELAY_SECONDS)]
    assert result["action"] == "restart" and result["status"] == "SCHEDULED"


@pytest.mark.asyncio
async def test_a_failure_becomes_a_tool_failure_with_the_reason():
    tool = PowerControlTool(PowerService(FakePowerBackend(blocked="Power actions are switched off in the test environment.")))

    with pytest.raises(ToolExecutionFailedError, match="switched off"):
        await tool.execute(CONTEXT, {"action": "lock"})


# ==========================================
# Through the real agent loop
# ==========================================


def power_step(action: str) -> PlannedStep:
    return PlannedStep(description=f"power control (action={action})", tool_name=TOOL, arguments={"action": action})


@pytest.mark.asyncio
async def test_a_shutdown_waits_for_the_user_and_happens_only_after_approval(db: DatabaseManager):
    backend = FakePowerBackend()
    async with Rig(db, extra_tools=(PowerControlTool(PowerService(backend)),)) as rig:
        _, waiting = await rig.ask([power_step("shutdown")], text="pc band karo")

        assert waiting.status == AgentStatus.WAITING_CONFIRMATION
        assert backend.calls == []

        item = await rig.approve(await rig.pending(waiting))
        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.COMPLETED
        assert backend.calls == [("shutdown", DEFAULT_DELAY_SECONDS)]


@pytest.mark.asyncio
async def test_a_declined_shutdown_never_happens(db: DatabaseManager):
    backend = FakePowerBackend()
    async with Rig(db, extra_tools=(PowerControlTool(PowerService(backend)),)) as rig:
        _, waiting = await rig.ask([power_step("restart")])
        item = await rig.reject(await rig.pending(waiting))

        await rig.controller.settle_confirmation(item)

        assert backend.calls == []
        assert "declined" in rig.said().lower() or "not done" in rig.said().lower()


@pytest.mark.asyncio
async def test_locking_runs_without_asking(db: DatabaseManager):
    backend = FakePowerBackend()
    async with Rig(db, extra_tools=(PowerControlTool(PowerService(backend)),)) as rig:
        _, result = await rig.ask([power_step("lock")], text="screen lock karo")

        assert result.status == AgentStatus.COMPLETED
        assert backend.calls == [("lock",)]
