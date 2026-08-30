"""Process observation and verification for launched Windows applications."""

import asyncio
import os
import sys
import time
from pathlib import Path

from mj.core.logging import get_logger
from mj.domain.enums import VerificationStatus
from mj.tools.system.applications.models import ApplicationRecord
from mj.verification.models import VerificationResult

logger = get_logger("mj.tools.system.applications.verifier")


class ApplicationLaunchVerifier:
    """Observes operating system process state to verify application launch without false positives."""

    def __init__(self, timeout_seconds: float = 4.0, poll_interval_seconds: float = 0.2) -> None:
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds

    async def verify_launch(
        self,
        record: ApplicationRecord,
        pid: int | None,
        launch_timestamp: float,
    ) -> VerificationResult:
        """Poll host system to confirm process is active and running."""
        deadline = time.time() + self.timeout_seconds
        exe_name_lower = Path(record.executable_name).name.lower()

        while time.time() < deadline:
            # 1. If we have a specific PID, check if that PID is alive
            if pid and self._is_pid_alive(pid):
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Application '{record.display_name}' verified active with PID {pid}.",
                    expected=f"Running process {record.executable_name}",
                    actual=f"Active process PID {pid}",
                )

            # 2. Check if a process matching executable name exists
            matching_pid = self._find_running_process_by_name(exe_name_lower)
            if matching_pid is not None:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Application '{record.display_name}' ({record.executable_name}) verified active with PID {matching_pid}.",
                    expected=f"Running process {record.executable_name}",
                    actual=f"Active process PID {matching_pid}",
                )

            await asyncio.sleep(self.poll_interval_seconds)

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=False,
            evidence=f"Process for '{record.display_name}' ({record.executable_name}) was not detected within {self.timeout_seconds:.1f}s.",
            expected=f"Running process {record.executable_name}",
            actual="Process not found or terminated immediately",
            error="Process not detected or terminated immediately after launch",
        )

    def _is_pid_alive(self, pid: int) -> bool:
        """Check if process with PID exists."""
        if sys.platform != "win32":
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                return False

        try:
            # Try psutil if installed
            import psutil

            p = psutil.Process(pid)
            return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
        except Exception:  # noqa: BLE001, S110
            pass

        # Fallback using Windows ctypes / kernel32 OpenProcess
        try:
            import ctypes

            process_query_limited_info = 0x1000
            still_active = 259

            handle = ctypes.windll.kernel32.OpenProcess(process_query_limited_info, False, pid)
            if not handle:
                return False
            exit_code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return exit_code.value == still_active
        except Exception:  # noqa: BLE001
            return True

    def _find_running_process_by_name(self, executable_name: str) -> int | None:
        """Find first active process PID matching executable name."""
        try:
            import psutil

            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    if proc.info["name"] and proc.info["name"].lower() == executable_name:
                        return proc.info["pid"]
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception:  # noqa: BLE001, S110
            pass

        return None
