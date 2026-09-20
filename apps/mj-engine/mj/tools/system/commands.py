"""Running a Windows program (shutdown.exe, powershell.exe) without blocking the event loop or opening a window.

The tools that use this take a `CommandRunner`, so their tests hand them a fake and assert on the exact command
line instead of ever starting a real program.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from dataclasses import dataclass
from typing import Protocol

_CREATE_NO_WINDOW = 0x08000000
"""Keeps a console window from flashing up when a program is started from the engine."""


class CommandError(Exception):
    """A program could not be run at all: it is missing, or it did not finish in time."""


@dataclass(frozen=True)
class CommandResult:
    """How a program finished."""

    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def message(self) -> str:
        """The first line the program printed, for an error message."""
        text = self.stderr.strip() or self.stdout.strip()
        return text.splitlines()[0] if text else ""


class CommandRunner(Protocol):
    """Runs a program and waits for it. Implementations never go through a shell."""

    async def __call__(self, args: list[str], *, timeout: float) -> CommandResult: ...


async def run_command(args: list[str], *, timeout: float) -> CommandResult:
    """Run `args` (no shell) and wait up to `timeout` seconds; the work happens on a thread, so the loop stays free."""

    def run() -> CommandResult:
        try:
            completed = subprocess.run(  # the arguments are fixed by the callers, never user text
                args,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except FileNotFoundError as err:
            raise CommandError(f"'{args[0]}' is not available on this PC") from err
        except subprocess.TimeoutExpired as err:
            raise CommandError(f"'{args[0]}' did not finish within {timeout:.0f} seconds") from err
        return CommandResult(
            returncode=completed.returncode,
            stdout=completed.stdout.decode("utf-8", errors="replace"),
            stderr=completed.stderr.decode("utf-8", errors="replace"),
        )

    return await asyncio.to_thread(run)
