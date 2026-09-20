"""Locking, sleeping, signing out, restarting and shutting down the PC.

The real backend refuses to do anything in the test environment, so an action that reaches it by mistake
(an approval replayed in an end-to-end run, a test that forgot to inject a fake) can never take down the
machine the tests run on. Tests give the service a fake backend and assert on what it was asked to do.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys
from collections.abc import Awaitable, Callable
from typing import Protocol

from mj.core.config import get_settings
from mj.tools.system.commands import CommandError, CommandResult, CommandRunner, run_command
from mj.tools.system.power.models import PowerAction, PowerControlResultData

logger = logging.getLogger("mj.tools.system.power")

DEFAULT_DELAY_SECONDS = 15
"""How long a shutdown or restart counts down, so there is time to say "cancel" and for unsaved work to be noticed."""

SLEEP_SETTLE_SECONDS = 5.0
"""How long sleep waits, so the reply saying it is happening reaches the screen first."""

_NOTHING_TO_ABORT = 1116
"""`shutdown /a` exit code when no shutdown is counting down."""

_COMMAND_TIMEOUT = 15.0


class PowerActionError(Exception):
    """The action could not be carried out. The message says why, in words fit to show the user."""


class PowerActionBlockedError(PowerActionError):
    """The action was refused on purpose."""


class PowerBackend(Protocol):
    """The operating system's side of each action."""

    async def ensure_available(self) -> None:
        """Raise PowerActionError now if power actions cannot be done here, rather than after a delay."""
        ...

    async def lock(self) -> None: ...
    async def sleep(self) -> None: ...
    async def hibernate(self) -> None: ...
    async def sign_out(self) -> None: ...
    async def restart(self, delay_seconds: int) -> None: ...
    async def shutdown(self, delay_seconds: int) -> None: ...
    async def cancel_pending(self) -> bool:
        """Stop a shutdown or restart that is counting down. False if there was none."""
        ...


def _lock_workstation() -> bool:
    return bool(ctypes.windll.user32.LockWorkStation())  # type: ignore[attr-defined]


def _suspend(hibernate: bool) -> bool:
    """SetSuspendState(hibernate, force, disableWakeEvents). Returns only after the PC has woken up again."""
    return bool(ctypes.windll.powrprof.SetSuspendState(int(hibernate), 0, 0))  # type: ignore[attr-defined]


class WindowsPowerBackend:
    """Windows: user32/powrprof for lock and sleep, shutdown.exe for the rest."""

    def __init__(
        self,
        runner: CommandRunner = run_command,
        lock_workstation: Callable[[], bool] = _lock_workstation,
        suspend: Callable[[bool], bool] = _suspend,
    ) -> None:
        self._runner = runner
        self._lock_workstation = lock_workstation
        self._suspend = suspend

    async def ensure_available(self) -> None:
        if get_settings().APP_ENV == "test":
            raise PowerActionBlockedError("Power actions are switched off in the test environment.")
        if sys.platform != "win32":
            raise PowerActionError("Power control is only available on Windows.")

    async def _shutdown_exe(self, what: str, *args: str) -> None:
        """Run shutdown.exe; the message of a failure starts with what was being attempted."""
        await self.ensure_available()
        try:
            result: CommandResult = await self._runner(["shutdown.exe", *args], timeout=_COMMAND_TIMEOUT)
        except CommandError as err:
            raise PowerActionError(f"Could not {what}: {err}") from err
        if not result.ok:
            raise PowerActionError(f"Could not {what}: {result.message or f'exit code {result.returncode}'}")

    async def lock(self) -> None:
        await self.ensure_available()
        if not await asyncio.to_thread(self._lock_workstation):
            raise PowerActionError("Windows would not lock the screen.")

    async def sleep(self) -> None:
        await self.ensure_available()
        # This call returns when the PC wakes up, not when it goes to sleep, so it is only ever run in the background.
        await asyncio.to_thread(self._suspend, False)

    async def hibernate(self) -> None:
        await self._shutdown_exe("hibernate", "/h")

    async def sign_out(self) -> None:
        await self._shutdown_exe("sign out", "/l")

    async def restart(self, delay_seconds: int) -> None:
        await self._shutdown_exe("restart", "/r", "/t", str(delay_seconds), "/c", "MJ is restarting this PC")

    async def shutdown(self, delay_seconds: int) -> None:
        await self._shutdown_exe("shut down", "/s", "/t", str(delay_seconds), "/c", "MJ is shutting down this PC")

    async def cancel_pending(self) -> bool:
        await self.ensure_available()
        try:
            result = await self._runner(["shutdown.exe", "/a"], timeout=_COMMAND_TIMEOUT)
        except CommandError as err:
            raise PowerActionError(f"Could not cancel the shutdown: {err}") from err
        if result.ok:
            return True
        if result.returncode == _NOTHING_TO_ABORT:
            return False
        raise PowerActionError(f"Could not cancel the shutdown: {result.message or f'exit code {result.returncode}'}")


class PowerService:
    """Turns a validated power request into calls on the backend."""

    def __init__(self, backend: PowerBackend | None = None, *, sleep_settle_seconds: float = SLEEP_SETTLE_SECONDS) -> None:
        self._backend: PowerBackend = backend or WindowsPowerBackend()
        self._settle = sleep_settle_seconds
        self._sleeping: set[asyncio.Task[None]] = set()

    async def execute(
        self, action: PowerAction, delay_seconds: int | None = None, *, dry_run: bool = False
    ) -> PowerControlResultData:
        delay = DEFAULT_DELAY_SECONDS if delay_seconds is None else delay_seconds

        if dry_run:
            return PowerControlResultData(
                action=action.value,
                status="DRY_RUN",
                delay_seconds=delay if action in (PowerAction.RESTART, PowerAction.SHUTDOWN) else None,
                message=f"Would run '{action.value}'. Nothing was done.",
            )

        await self._backend.ensure_available()

        if action == PowerAction.LOCK:
            await self._backend.lock()
            return PowerControlResultData(action=action.value, status="COMPLETED", message="The screen is locked.")

        if action == PowerAction.SIGN_OUT:
            await self._backend.sign_out()
            return PowerControlResultData(action=action.value, status="COMPLETED", message="Signing out of Windows now.")

        if action == PowerAction.HIBERNATE:
            # Not delayed like sleep: it can fail (hibernation is off on many PCs) and that has to reach the user.
            await self._backend.hibernate()
            return PowerControlResultData(action=action.value, status="COMPLETED", message="Hibernating now.")

        if action == PowerAction.SLEEP:
            self._sleep_soon()
            return PowerControlResultData(
                action=action.value,
                status="SCHEDULED",
                delay_seconds=round(self._settle),
                message="The PC will go to sleep in a few seconds.",
            )

        if action in (PowerAction.RESTART, PowerAction.SHUTDOWN):
            if action == PowerAction.RESTART:
                await self._backend.restart(delay)
                what = "restart"
            else:
                await self._backend.shutdown(delay)
                what = "shut down"
            return PowerControlResultData(
                action=action.value,
                status="SCHEDULED",
                delay_seconds=delay,
                message=f"The PC will {what} in {delay} seconds. Say cancel to stop it.",
            )

        return await self._cancel()

    async def _cancel(self) -> PowerControlResultData:
        stopped_sleep = self._stop_sleep()
        stopped_countdown = await self._backend.cancel_pending()
        if stopped_sleep or stopped_countdown:
            return PowerControlResultData(
                action=PowerAction.CANCEL.value, status="COMPLETED", message="Cancelled. The PC will stay on."
            )
        return PowerControlResultData(
            action=PowerAction.CANCEL.value,
            status="NOTHING_TO_CANCEL",
            message="There was no shutdown, restart or sleep to cancel.",
        )

    def _sleep_soon(self) -> None:
        """Put the PC to sleep after the settle time, in the background."""
        step: Callable[[], Awaitable[None]] = self._backend.sleep

        async def run() -> None:
            await asyncio.sleep(self._settle)
            try:
                await step()
            except PowerActionError:
                logger.warning("Going to sleep failed", exc_info=True)

        task = asyncio.ensure_future(run())
        self._sleeping.add(task)
        task.add_done_callback(self._sleeping.discard)

    def _stop_sleep(self) -> bool:
        waiting = [task for task in self._sleeping if not task.done()]
        for task in waiting:
            task.cancel()
        return bool(waiting)
