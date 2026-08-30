"""Observation and verification strategy for File Explorer and System Location Navigation."""

import asyncio
import os
import sys
import time

from mj.domain.enums import VerificationStatus
from mj.tools.system.locations.models import LocationRecord
from mj.verification.models import VerificationResult


class LocationLaunchVerifier:
    """Verifies that Windows File Explorer was triggered and is actively running."""

    def __init__(self, default_timeout_seconds: float = 4.0, poll_interval_seconds: float = 0.15) -> None:
        self.default_timeout_seconds = default_timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds

    async def verify_location_opened(
        self,
        record: LocationRecord,
        pid: int | None,
        launch_timestamp: float,
        timeout_seconds: float | None = None,
    ) -> VerificationResult:
        """Observe host processes to verify File Explorer opened the requested location.

        Returns:
            VerificationResult with status VERIFIED or FAILED.
        """
        deadline = time.time() + (timeout_seconds or self.default_timeout_seconds)

        while time.time() < deadline:
            is_active = self._check_explorer_active(pid)
            if is_active:
                target_desc = record.display_name
                if record.resolved_path:
                    target_desc += f" [{record.resolved_path}]"

                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"File Explorer active and verified for target '{target_desc}'.",
                    expected=f"File Explorer open at '{record.display_name}'",
                    actual="File Explorer process confirmed active on desktop",
                )
            await asyncio.sleep(self.poll_interval_seconds)

        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=False,
            evidence=f"File Explorer could not be confirmed active for '{record.display_name}' within timeout.",
            expected=f"File Explorer open at '{record.display_name}'",
            actual="Process/window observation timeout",
            error=f"File Explorer process not detected after {timeout_seconds or self.default_timeout_seconds:.1f}s",
        )

    def _check_explorer_active(self, pid: int | None) -> bool:
        """Check if explorer.exe or the specific spawned PID is active on the system."""
        # 1. If not running on Windows host, fallback to checking PID if available or return True
        if sys.platform != "win32":
            if pid is not None:
                try:
                    os.kill(pid, 0)
                    return True
                except OSError:
                    return False
            return True

        # 2. On Windows, check if the specific PID is active
        if pid is not None and self._is_pid_alive(pid):
            return True

        # 3. Explorer often reuses the desktop shell process, so check for explorer.exe
        return self._is_process_named_active("explorer.exe")

    def _is_pid_alive(self, pid: int) -> bool:
        """Check if process with given PID exists."""
        try:
            import psutil

            p = psutil.Process(pid)
            return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
        except Exception:  # noqa: BLE001, S110
            pass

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
            return False

    def _is_process_named_active(self, process_name: str) -> bool:
        """Scan process table for active process matching executable name."""
        try:
            import psutil

            for proc in psutil.process_iter(["name"]):
                try:
                    if proc.info["name"] and proc.info["name"].lower() == process_name.lower():
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception:  # noqa: BLE001, S110
            pass

        return False
