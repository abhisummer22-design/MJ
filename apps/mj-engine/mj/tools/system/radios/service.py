"""Wi-Fi and Bluetooth: report whether they are on, and switch them.

Windows exposes the radios through the WinRT `Windows.Devices.Radios` API, the same one behind the Wi-Fi and
Bluetooth toggles in Quick Settings. It needs no administrator rights, but it is only reachable from
PowerShell, so the backend runs one short script per call and reads back JSON. Nothing the user or a model
typed ever goes into that script: it is built from two fixed words (the radio kind and On/Off).

The real backend will not *change* a radio in the test environment, so a call that reaches it by mistake cannot
cut the network of the machine running the tests. Reading is allowed.
"""

from __future__ import annotations

import base64
import json
import sys
from dataclasses import dataclass
from typing import Any, Protocol

from mj.core.config import get_settings
from mj.tools.system.commands import CommandError, CommandRunner, run_command
from mj.tools.system.radios.models import RadioAction, RadioControlResultData, RadioKind

_COMMAND_TIMEOUT = 25.0

_LABELS = {RadioKind.WIFI: "Wi-Fi", RadioKind.BLUETOOTH: "Bluetooth"}

_WINRT_KINDS = {RadioKind.WIFI: "WiFi", RadioKind.BLUETOOTH: "Bluetooth"}
"""`Windows.Devices.Radios.RadioKind` member for each radio."""


class RadioError(Exception):
    """The radio could not be read or switched. The message says why, in words fit to show the user."""


class RadioNotFoundError(RadioError):
    """This PC has no radio of that kind."""


class RadioBlockedError(RadioError):
    """The change was refused on purpose."""


@dataclass(frozen=True)
class RadioInfo:
    """One radio as Windows reports it."""

    kind: str
    name: str
    state: str
    """on, off, disabled (by Windows or a hardware switch) or unknown."""


@dataclass(frozen=True)
class RadioChange:
    """A radio before and after a switch was attempted."""

    previous: RadioInfo
    current: RadioInfo


class RadioBackend(Protocol):
    async def list_radios(self) -> list[RadioInfo]: ...

    async def set_radio(self, kind: RadioKind, on: bool) -> RadioChange:
        """Switch the first radio of `kind`. Raises RadioNotFoundError if there is none."""
        ...


_PRELUDE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($operation, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    if (-not $task.Wait(15000)) { throw 'The radio service did not answer in time.' }
    $task.Result
}
[void][Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime]
[void][Windows.Devices.Radios.RadioAccessStatus, Windows.System.Devices, ContentType = WindowsRuntime]
[void][Windows.Devices.Radios.RadioState, Windows.System.Devices, ContentType = WindowsRuntime]
$listType = [System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]
$accessType = [Windows.Devices.Radios.RadioAccessStatus]
function Snapshot($radio) { [ordered]@{ kind = $radio.Kind.ToString(); name = $radio.Name; state = $radio.State.ToString() } }
function Fail($message) { ConvertTo-Json -Compress -InputObject ([ordered]@{ error = $message }); exit 0 }
$access = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) $accessType
if ($access.ToString() -ne 'Allowed') {
    Fail ('Windows does not let apps control the radios (' + $access + '). Turn on "Let apps control device radios" in Settings > Privacy & security > Radios.')
}
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) $listType
"""

_LIST_BODY = r"""
ConvertTo-Json -Compress -InputObject ([ordered]@{ radios = @($radios | ForEach-Object { Snapshot $_ }) })
"""

_SET_BODY = r"""
$radio = $radios | Where-Object { $_.Kind.ToString() -eq '{kind}' } | Select-Object -First 1
if ($null -eq $radio) { ConvertTo-Json -Compress -InputObject ([ordered]@{ missing = $true }); exit 0 }
$before = Snapshot $radio
if ($before.state -eq 'Disabled' -or $before.state -eq '{target}') {
    ConvertTo-Json -Compress -InputObject ([ordered]@{ previous = $before; current = $before }); exit 0
}
$result = Await ($radio.SetStateAsync([Windows.Devices.Radios.RadioState]::{target})) $accessType
if ($result.ToString() -ne 'Allowed') { Fail ('Windows refused to switch the radio (' + $result + ').') }
Start-Sleep -Milliseconds 700
$radio = (Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) $listType | Where-Object { $_.Kind.ToString() -eq '{kind}' } | Select-Object -First 1)
ConvertTo-Json -Compress -InputObject ([ordered]@{ previous = $before; current = (Snapshot $radio) })
"""


def build_script(kind: RadioKind | None = None, on: bool | None = None) -> str:
    """The PowerShell to run: list every radio, or switch the given kind on or off."""
    if kind is None or on is None:
        return _PRELUDE + _LIST_BODY
    body = _SET_BODY.replace("{kind}", _WINRT_KINDS[kind]).replace("{target}", "On" if on else "Off")
    return _PRELUDE + body


def _encoded(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _info(raw: dict[str, str]) -> RadioInfo:
    winrt_kind = raw.get("kind", "")
    return RadioInfo(
        kind={"WiFi": "wifi", "Bluetooth": "bluetooth"}.get(winrt_kind, winrt_kind.lower()),
        name=raw.get("name", ""),
        state=raw.get("state", "Unknown").lower(),
    )


class WindowsRadioBackend:
    """Windows: the WinRT radio API, through a short PowerShell script."""

    def __init__(self, runner: CommandRunner = run_command) -> None:
        self._runner = runner

    async def _run(self, script: str) -> dict[str, Any]:
        if sys.platform != "win32":
            raise RadioError("Wi-Fi and Bluetooth control is only available on Windows.")
        args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", _encoded(script)]
        try:
            result = await self._runner(args, timeout=_COMMAND_TIMEOUT)
        except CommandError as err:
            raise RadioError(f"Could not reach the radio service: {err}") from err
        if not result.ok:
            raise RadioError(f"Could not read the radios: {result.message or f'exit code {result.returncode}'}")
        try:
            data = json.loads(result.stdout.lstrip("\ufeff").strip())  # PowerShell may put a byte-order mark first
        except json.JSONDecodeError as err:
            raise RadioError("Windows gave an answer about the radios that could not be understood.") from err
        if not isinstance(data, dict):
            raise RadioError("Windows gave an answer about the radios that could not be understood.")
        if data.get("error"):
            raise RadioError(str(data["error"]))
        return data

    async def list_radios(self) -> list[RadioInfo]:
        data = await self._run(build_script())
        return [_info(raw) for raw in data.get("radios") or []]

    async def set_radio(self, kind: RadioKind, on: bool) -> RadioChange:
        if get_settings().APP_ENV == "test":
            raise RadioBlockedError("Changing Wi-Fi or Bluetooth is switched off in the test environment.")
        data = await self._run(build_script(kind, on))
        if data.get("missing"):
            raise RadioNotFoundError(f"No {_LABELS[kind]} adapter was found on this PC.")
        return RadioChange(previous=_info(data["previous"]), current=_info(data["current"]))


class RadioService:
    """Turns a validated radio request into calls on the backend, and checks the result."""

    def __init__(self, backend: RadioBackend | None = None) -> None:
        self._backend: RadioBackend = backend or WindowsRadioBackend()

    async def execute(self, radio: RadioKind, action: RadioAction, *, dry_run: bool = False) -> RadioControlResultData:
        label = _LABELS[radio]

        if action == RadioAction.STATUS or dry_run:
            found = next((info for info in await self._backend.list_radios() if info.kind == radio.value), None)
            if found is None:
                raise RadioNotFoundError(f"No {label} adapter was found on this PC.")
            if action == RadioAction.STATUS:
                return RadioControlResultData(
                    radio=radio.value,
                    action=action.value,
                    state=found.state,
                    adapter=found.name,
                    message=f"{label} is {found.state}.",
                )
            return RadioControlResultData(
                radio=radio.value,
                action=action.value,
                state=found.state,
                adapter=found.name,
                status="DRY_RUN",
                message=f"Would turn {label} {action.value}. Nothing was changed.",
            )

        turn_on = action == RadioAction.ON
        change = await self._backend.set_radio(radio, turn_on)
        want = "on" if turn_on else "off"

        if change.current.state == "disabled":
            raise RadioError(
                f"{label} is disabled by Windows (airplane mode or a hardware switch), so MJ cannot turn it {want}."
            )
        if change.previous.state == want:
            return RadioControlResultData(
                radio=radio.value,
                action=action.value,
                state=change.current.state,
                previous_state=change.previous.state,
                adapter=change.current.name,
                message=f"{label} was already {want}.",
            )
        if change.current.state != want:
            raise RadioError(f"Windows did not turn {label} {want}; it is still {change.current.state}.")
        return RadioControlResultData(
            radio=radio.value,
            action=action.value,
            state=change.current.state,
            previous_state=change.previous.state,
            adapter=change.current.name,
            changed=True,
            message=f"{label} is now {want}.",
        )
