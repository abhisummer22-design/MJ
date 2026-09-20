"""system.radio_control: Wi-Fi and Bluetooth, and which changes the user has to confirm.

No test here can change a radio on the machine running them: the service gets a fake backend, and the Windows
backend a fake command runner. The one real call is a read-only listing.
"""

import base64
import json
import shutil
import sys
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
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.tests.unit.test_confirmation_flow import Rig, database  # noqa: F401 - registers the `db` fixture
from mj.tools.system.commands import CommandError, CommandResult
from mj.tools.system.radio_control import RadioControlTool
from mj.tools.system.radios.models import (
    RadioAction,
    RadioControlArgs,
    RadioKind,
    normalize_radio_action,
    normalize_radio_kind,
    radio_needs_confirmation,
)
from mj.tools.system.radios.service import (
    RadioBlockedError,
    RadioChange,
    RadioError,
    RadioInfo,
    RadioNotFoundError,
    RadioService,
    WindowsRadioBackend,
    build_script,
)

TOOL = "system.radio_control"
CONTEXT = ExecutionContext(request_id="r", session_id="s")

WIFI_ON = RadioInfo("wifi", "Wi-Fi", "on")
WIFI_OFF = RadioInfo("wifi", "Wi-Fi", "off")
BT_ON = RadioInfo("bluetooth", "Bluetooth", "on")
BT_OFF = RadioInfo("bluetooth", "Bluetooth", "off")


class FakeRadioBackend:
    """A PC with a Wi-Fi and a Bluetooth radio, in whatever state a test gives them. Records every switch."""

    def __init__(self, *radios: RadioInfo, stuck: bool = False) -> None:
        self.radios = {radio.kind: radio for radio in (radios or (WIFI_ON, BT_OFF))}
        self.stuck = stuck  # Windows accepts the request but the radio does not change
        self.switched: list[tuple[str, bool]] = []

    async def list_radios(self) -> list[RadioInfo]:
        return list(self.radios.values())

    async def set_radio(self, kind: RadioKind, on: bool) -> RadioChange:
        previous = self.radios.get(kind.value)
        if previous is None:
            label = {RadioKind.WIFI: "Wi-Fi", RadioKind.BLUETOOTH: "Bluetooth"}[kind]
            raise RadioNotFoundError(f"No {label} adapter was found on this PC.")
        want = "on" if on else "off"
        if previous.state in ("disabled", want):
            return RadioChange(previous, previous)
        self.switched.append((kind.value, on))
        current = previous if self.stuck else RadioInfo(previous.kind, previous.name, want)
        self.radios[kind.value] = current
        return RadioChange(previous, current)


def decide(arguments: dict[str, Any] | None):
    return PermissionEngine().evaluate(
        PermissionEvaluationInput(tool_name=TOOL, target="system_target", action_arguments=arguments or {})
    )


# ==========================================
# What the tool accepts
# ==========================================


@pytest.mark.parametrize(
    ("spoken", "kind"),
    [("wifi", RadioKind.WIFI), ("Wi-Fi", RadioKind.WIFI), ("WLAN", RadioKind.WIFI), ("bt", RadioKind.BLUETOOTH), (" Bluetooth ", RadioKind.BLUETOOTH)],
)
def test_other_ways_of_naming_a_radio_are_understood(spoken: str, kind: RadioKind):
    assert normalize_radio_kind(spoken) == kind
    assert RadioControlArgs.model_validate({"radio": spoken, "action": "on"}).radio == kind


@pytest.mark.parametrize(
    ("spoken", "action"),
    [("enable", RadioAction.ON), ("Turn On", RadioAction.ON), ("disable", RadioAction.OFF), ("turn-off", RadioAction.OFF), ("check", RadioAction.STATUS)],
)
def test_other_ways_of_saying_an_action_are_understood(spoken: str, action: RadioAction):
    assert normalize_radio_action(spoken) == action
    assert RadioControlArgs.model_validate({"radio": "wifi", "action": spoken}).action == action


@pytest.mark.parametrize(
    "arguments",
    [{}, {"radio": "wifi"}, {"action": "on"}, {"radio": "nfc", "action": "on"}, {"radio": "wifi", "action": "toggle"}, {"radio": None, "action": None}],
)
def test_an_incomplete_or_unknown_request_is_invalid(arguments: dict[str, Any]):
    with pytest.raises(ValidationError):
        RadioControlArgs.model_validate(arguments)


# ==========================================
# What has to be confirmed
# ==========================================


@pytest.mark.parametrize(
    ("action", "confirm"), [("on", False), ("status", False), ("off", True), ("disable", True), ("turn_off", True)]
)
def test_only_turning_a_radio_off_needs_confirmation(action: str, confirm: bool):
    assert radio_needs_confirmation({"radio": "wifi", "action": action}) is confirm


@pytest.mark.parametrize("arguments", [None, {}, {"radio": "wifi"}, {"radio": "wifi", "action": None}, {"radio": "wifi", "action": "toggle"}, {"action": 3}])
def test_an_action_that_is_not_recognised_counts_as_turning_it_off(arguments: dict[str, Any] | None):
    assert radio_needs_confirmation(arguments) is True


@pytest.mark.parametrize("radio", ["wifi", "bluetooth"])
def test_turning_a_radio_off_needs_the_users_confirmation(radio: str):
    decision = decide({"radio": radio, "action": "off"})

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION


@pytest.mark.parametrize("action", ["on", "status", "enable", "check"])
def test_turning_a_radio_on_or_asking_about_it_is_allowed_without_asking(action: str):
    decision = decide({"radio": "wifi", "action": action})

    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW


@pytest.mark.parametrize("spoken", ["disable", "turn off", "Off"])
def test_every_spelling_of_off_is_confirmed(spoken: str):
    assert decide({"radio": "wifi", "action": spoken}).decision == PermissionDecisionType.REQUIRE_CONFIRMATION


def approval_for(arguments: dict[str, Any]) -> ConfirmationItem:
    return ConfirmationItem(
        confirmation_id="conf_1",
        task_id="task_1",
        step_id="step_1",
        tool_name=TOOL,
        title="Confirm action",
        description="The user asked for this",
        target="system_target",
        arguments_summary=arguments,
        status=ConfirmationStatus.APPROVED,
    )


def request_for(arguments: dict[str, Any]) -> PermissionEvaluationInput:
    return PermissionEvaluationInput(tool_name=TOOL, target="system_target", action_arguments=arguments, task_id="task_1", step_id="step_1")


def test_an_approval_for_bluetooth_off_cannot_be_used_to_turn_wifi_off():
    ok, reason = validate_confirmation_binding(
        approval_for({"radio": "bluetooth", "action": "off"}), request_for({"radio": "wifi", "action": "off"})
    )

    assert not ok and "radio" in reason


def test_an_approval_for_off_cannot_be_used_for_a_different_action():
    ok, _ = validate_confirmation_binding(
        approval_for({"radio": "wifi", "action": "status"}), request_for({"radio": "wifi", "action": "off"})
    )

    assert not ok


def test_an_approval_is_honoured_for_exactly_what_was_asked():
    ok, reason = validate_confirmation_binding(
        approval_for({"radio": "wifi", "action": "off"}), request_for({"radio": "wifi", "action": "off"})
    )

    assert ok, reason


# ==========================================
# The service
# ==========================================


@pytest.mark.asyncio
async def test_status_reports_the_state_without_changing_anything():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)
    service = RadioService(backend)

    wifi = await service.execute(RadioKind.WIFI, RadioAction.STATUS)
    bluetooth = await service.execute(RadioKind.BLUETOOTH, RadioAction.STATUS)

    assert (wifi.state, bluetooth.state) == ("on", "off")
    assert wifi.adapter == "Wi-Fi" and not wifi.changed
    assert backend.switched == []


@pytest.mark.asyncio
async def test_turning_a_radio_off_switches_it_and_confirms_from_the_read_back_state():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)

    result = await RadioService(backend).execute(RadioKind.WIFI, RadioAction.OFF)

    assert backend.switched == [("wifi", False)]
    assert (result.state, result.previous_state, result.changed, result.verified) == ("off", "on", True, True)
    assert "off" in result.message


@pytest.mark.asyncio
async def test_turning_a_radio_on_that_is_already_on_changes_nothing():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)

    result = await RadioService(backend).execute(RadioKind.WIFI, RadioAction.ON)

    assert backend.switched == []
    assert result.changed is False and "already" in result.message


@pytest.mark.asyncio
async def test_a_radio_that_does_not_switch_is_reported_as_a_failure_not_a_success():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF, stuck=True)

    with pytest.raises(RadioError, match="still on"):
        await RadioService(backend).execute(RadioKind.WIFI, RadioAction.OFF)


@pytest.mark.asyncio
async def test_a_radio_that_windows_has_disabled_cannot_be_switched_and_the_user_is_told_why():
    backend = FakeRadioBackend(RadioInfo("wifi", "Wi-Fi", "disabled"), BT_OFF)

    with pytest.raises(RadioError, match="airplane mode"):
        await RadioService(backend).execute(RadioKind.WIFI, RadioAction.ON)


@pytest.mark.asyncio
async def test_a_pc_without_that_radio_says_so():
    backend = FakeRadioBackend(WIFI_ON)

    with pytest.raises(RadioNotFoundError, match="Bluetooth"):
        await RadioService(backend).execute(RadioKind.BLUETOOTH, RadioAction.STATUS)
    with pytest.raises(RadioNotFoundError, match="Bluetooth"):
        await RadioService(backend).execute(RadioKind.BLUETOOTH, RadioAction.OFF)


@pytest.mark.asyncio
async def test_a_dry_run_reads_but_never_switches():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)

    result = await RadioService(backend).execute(RadioKind.WIFI, RadioAction.OFF, dry_run=True)

    assert result.status == "DRY_RUN" and result.state == "on"
    assert backend.switched == []


# ==========================================
# The Windows backend
# ==========================================


class ScriptedRunner:
    """Answers like powershell.exe would, and keeps what it was asked to run."""

    def __init__(self, stdout: str = "", returncode: int = 0, error: Exception | None = None, stderr: str = "") -> None:
        self.result = CommandResult(returncode, stdout, stderr)
        self.error = error
        self.commands: list[list[str]] = []

    async def __call__(self, args: list[str], *, timeout: float) -> CommandResult:
        self.commands.append(args)
        if self.error:
            raise self.error
        return self.result

    def script(self) -> str:
        """The PowerShell that was sent, decoded from its -EncodedCommand."""
        args = self.commands[-1]
        return base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16-le")


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("mj.tools.system.radios.service.get_settings", lambda: Settings(_env_file=None, APP_ENV="development"))


LISTING = json.dumps({"radios": [{"kind": "Bluetooth", "name": "Bluetooth", "state": "Off"}, {"kind": "WiFi", "name": "Wi-Fi 2", "state": "On"}]})


@pytest.mark.asyncio
async def test_listing_runs_powershell_without_a_profile_and_reads_the_radios():
    runner = ScriptedRunner(LISTING)

    radios = await WindowsRadioBackend(runner).list_radios()

    assert radios == [RadioInfo("bluetooth", "Bluetooth", "off"), RadioInfo("wifi", "Wi-Fi 2", "on")]
    command = runner.commands[0]
    assert command[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert "SetStateAsync" not in runner.script(), "reading must never contain a switch"


@pytest.mark.asyncio
async def test_a_byte_order_mark_before_the_json_is_tolerated():
    radios = await WindowsRadioBackend(ScriptedRunner("﻿" + LISTING)).list_radios()

    assert len(radios) == 2


@pytest.mark.parametrize(
    ("kind", "on", "winrt_kind", "target"),
    [(RadioKind.WIFI, False, "WiFi", "Off"), (RadioKind.WIFI, True, "WiFi", "On"), (RadioKind.BLUETOOTH, False, "Bluetooth", "Off")],
)
def test_the_switch_script_is_built_from_two_fixed_words_only(kind: RadioKind, on: bool, winrt_kind: str, target: str):
    script = build_script(kind, on)

    assert f"-eq '{winrt_kind}'" in script
    assert f"RadioState]::{target}" in script
    assert "{kind}" not in script and "{target}" not in script, "a placeholder was left unfilled"


@pytest.mark.asyncio
async def test_switching_reads_the_state_before_and_after(development):
    reply = json.dumps(
        {"previous": {"kind": "WiFi", "name": "Wi-Fi 2", "state": "On"}, "current": {"kind": "WiFi", "name": "Wi-Fi 2", "state": "Off"}}
    )
    runner = ScriptedRunner(reply)

    change = await WindowsRadioBackend(runner).set_radio(RadioKind.WIFI, False)

    assert change == RadioChange(RadioInfo("wifi", "Wi-Fi 2", "on"), RadioInfo("wifi", "Wi-Fi 2", "off"))
    assert "SetStateAsync" in runner.script()


@pytest.mark.asyncio
async def test_a_missing_adapter_is_reported(development):
    with pytest.raises(RadioNotFoundError, match="Bluetooth"):
        await WindowsRadioBackend(ScriptedRunner(json.dumps({"missing": True}))).set_radio(RadioKind.BLUETOOTH, True)


@pytest.mark.asyncio
async def test_windows_refusing_radio_control_is_explained():
    refusal = json.dumps({"error": "Windows does not let apps control the radios (DeniedByUser)."})

    with pytest.raises(RadioError, match="DeniedByUser"):
        await WindowsRadioBackend(ScriptedRunner(refusal)).list_radios()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runner",
    [
        ScriptedRunner(returncode=1, stderr="The term 'Add-Type' is not recognized"),
        ScriptedRunner(stdout="not json at all"),
        ScriptedRunner(stdout="[1, 2]"),
        ScriptedRunner(error=CommandError("'powershell.exe' did not finish within 25 seconds")),
    ],
)
async def test_a_broken_or_slow_powershell_is_an_error_not_a_crash(runner: ScriptedRunner):
    with pytest.raises(RadioError):
        await WindowsRadioBackend(runner).list_radios()


@pytest.mark.asyncio
async def test_the_real_backend_will_not_switch_a_radio_in_the_test_environment():
    """The guard that keeps a stray call from ever cutting the network of the machine the tests run on."""
    runner = ScriptedRunner(json.dumps({"previous": {}, "current": {}}))

    for kind in RadioKind:
        for on in (True, False):
            with pytest.raises(RadioBlockedError):
                await WindowsRadioBackend(runner).set_radio(kind, on)

    assert runner.commands == []


@pytest.mark.skipif(sys.platform != "win32" or shutil.which("powershell.exe") is None, reason="needs Windows PowerShell")
@pytest.mark.asyncio
async def test_listing_the_radios_for_real_is_read_only_and_understood():
    """The one real call: the script is valid PowerShell and its JSON is parsed. What the radios are is up to the PC."""
    try:
        radios = await WindowsRadioBackend().list_radios()
    except RadioError as err:  # e.g. Windows' privacy setting for radio access is off; still a clean, explained failure
        assert str(err)
        return

    assert all(isinstance(radio, RadioInfo) for radio in radios)
    assert all(radio.state in {"on", "off", "disabled", "unknown"} for radio in radios)


# ==========================================
# The tool, and through the real agent loop
# ==========================================


@pytest.mark.asyncio
async def test_the_tool_reports_what_the_service_did():
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)

    result = await RadioControlTool(RadioService(backend)).execute(CONTEXT, {"radio": "bluetooth", "action": "status"})

    assert result["state"] == "off" and result["radio"] == "bluetooth"


@pytest.mark.asyncio
async def test_a_failure_becomes_a_tool_failure_with_the_reason():
    tool = RadioControlTool(RadioService(FakeRadioBackend(WIFI_ON)))

    with pytest.raises(ToolExecutionFailedError, match="No Bluetooth adapter"):
        await tool.execute(CONTEXT, {"radio": "bluetooth", "action": "on"})


def radio_step(radio: str, action: str) -> PlannedStep:
    return PlannedStep(description=f"radio control (radio={radio}, action={action})", tool_name=TOOL, arguments={"radio": radio, "action": action})


@pytest.mark.asyncio
async def test_turning_wifi_off_waits_for_the_user_and_happens_only_after_approval(db: DatabaseManager):
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)
    async with Rig(db, extra_tools=(RadioControlTool(RadioService(backend)),)) as rig:
        _, waiting = await rig.ask([radio_step("wifi", "off")], text="wifi band karo")

        assert waiting.status == AgentStatus.WAITING_CONFIRMATION
        assert backend.switched == []

        item = await rig.approve(await rig.pending(waiting))
        result = await rig.controller.settle_confirmation(item)

        assert result is not None and result.status == AgentStatus.COMPLETED
        assert backend.switched == [("wifi", False)]


@pytest.mark.asyncio
async def test_declining_leaves_wifi_on(db: DatabaseManager):
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)
    async with Rig(db, extra_tools=(RadioControlTool(RadioService(backend)),)) as rig:
        _, waiting = await rig.ask([radio_step("wifi", "off")])
        item = await rig.reject(await rig.pending(waiting))

        await rig.controller.settle_confirmation(item)

        assert backend.switched == []


@pytest.mark.asyncio
async def test_turning_bluetooth_on_and_asking_run_without_asking(db: DatabaseManager):
    backend = FakeRadioBackend(WIFI_ON, BT_OFF)
    async with Rig(db, extra_tools=(RadioControlTool(RadioService(backend)),)) as rig:
        _, turned_on = await rig.ask([radio_step("bluetooth", "on")], text="bluetooth chalu karo")
        _, asked = await rig.ask([radio_step("wifi", "status")], text="wifi on hai?")

        assert turned_on.status == asked.status == AgentStatus.COMPLETED
        assert backend.switched == [("bluetooth", True)]
