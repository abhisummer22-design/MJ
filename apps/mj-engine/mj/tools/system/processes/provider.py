"""Process providers for Windows native psutil integration and deterministic test fakes."""

import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.processes.errors import (
    ProcessAccessDeniedError,
    ProcessEnumerationFailedError,
    ProcessMonitorTimeoutError,
)
from mj.tools.system.processes.models import ProcessInfo

logger = get_logger("mj.tools.system.processes.provider")


class BaseProcessProvider(ABC):
    """Abstract contract for platform process enumeration and metric inspection."""

    @abstractmethod
    async def get_all_processes(self) -> list[ProcessInfo]:
        """Enumerate and collect normalized resource records for all running processes."""

    @abstractmethod
    async def count_processes(self) -> int:
        """Return the current count of active processes."""

    @abstractmethod
    async def process_exists(self, pid: int) -> bool:
        """Lightweight existence check for a specific PID."""


class WindowsProcessProvider(BaseProcessProvider):
    """Windows process provider using psutil for non-blocking process inspection."""

    def __init__(self) -> None:
        self._psutil_checked = False

    def _get_psutil(self) -> Any:
        try:
            import psutil
            return psutil
        except ImportError as err:
            raise ProcessEnumerationFailedError("psutil library is required for Windows process monitoring") from err

    def _collect_processes_sync(self) -> list[ProcessInfo]:
        """Synchronous process enumeration executed inside a worker thread."""
        psutil = self._get_psutil()
        records: list[ProcessInfo] = []

        attrs = ["pid", "name", "exe", "username", "status", "create_time"]

        for proc in psutil.process_iter(attrs=attrs, ad_value=None):
            try:
                # psutil process info dictionary
                info = proc.info
                pid = info.get("pid")
                if pid is None:
                    continue

                name = info.get("name") or f"PID_{pid}"
                exe = info.get("exe")
                username = info.get("username")
                status = info.get("status")
                create_time = info.get("create_time")

                # CPU percent (non-blocking read)
                try:
                    cpu = proc.cpu_percent(interval=None)
                except Exception:
                    cpu = 0.0

                # Memory info (RSS bytes and percent)
                try:
                    mem_info = proc.memory_info()
                    mem_bytes = getattr(mem_info, "rss", 0)
                except Exception:
                    mem_bytes = 0

                try:
                    mem_pct = proc.memory_percent()
                except Exception:
                    mem_pct = 0.0

                records.append(
                    ProcessInfo(
                        pid=pid,
                        name=name,
                        exe=exe,
                        username=username,
                        cpu_percent=round(float(cpu or 0.0), 1),
                        memory_bytes=int(mem_bytes or 0),
                        memory_percent=round(float(mem_pct or 0.0), 2),
                        status=str(status) if status else None,
                        create_time=float(create_time) if create_time else None,
                        verified=True,
                    )
                )

            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                # Process exited between iteration and metric read: normal race condition
                continue
            except psutil.AccessDenied:
                # Protected system process (e.g. System, Registry, audiodg)
                try:
                    p_name = proc.name() or f"PID_{proc.pid}"
                except Exception:
                    p_name = f"PID_{proc.pid}"
                records.append(
                    ProcessInfo(
                        pid=proc.pid,
                        name=p_name,
                        exe=None,
                        username=None,
                        cpu_percent=0.0,
                        memory_bytes=0,
                        memory_percent=0.0,
                        status="access_denied",
                        create_time=None,
                        verified=True,
                    )
                )
            except Exception as err:
                logger.debug(f"Skipping process PID {getattr(proc, 'pid', 'unknown')} due to read error: {err}")
                continue

        return records

    async def get_all_processes(self) -> list[ProcessInfo]:
        """Asynchronously enumerate all running processes via worker thread."""
        try:
            return await asyncio.to_thread(self._collect_processes_sync)
        except Exception as err:
            logger.error(f"Windows process enumeration failed: {err}")
            raise ProcessEnumerationFailedError(f"Failed to enumerate Windows processes: {err}") from err

    async def count_processes(self) -> int:
        """Return the number of active system processes."""
        psutil = self._get_psutil()
        try:
            pids = await asyncio.to_thread(psutil.pids)
            return len(pids)
        except Exception as err:
            logger.error(f"Failed to count Windows processes: {err}")
            raise ProcessEnumerationFailedError(f"Failed to count Windows processes: {err}") from err

    async def process_exists(self, pid: int) -> bool:
        """Lightweight existence check for process PID."""
        psutil = self._get_psutil()
        try:
            return await asyncio.to_thread(psutil.pid_exists, pid)
        except Exception:
            return False


class FakeProcessProvider(BaseProcessProvider):
    """Deterministic fake process provider for unit testing."""

    def __init__(self, processes: list[ProcessInfo] | None = None) -> None:
        self.processes: list[ProcessInfo] = processes if processes is not None else [
            ProcessInfo(
                pid=1001,
                name="chrome.exe",
                exe="C:\\Program Files\\Google\\Chrome\\chrome.exe",
                username="Abhi",
                cpu_percent=14.5,
                memory_bytes=524288000,  # 500 MB
                memory_percent=3.2,
                status="running",
                create_time=time.time() - 3600,
                verified=True,
            ),
            ProcessInfo(
                pid=1002,
                name="chrome.exe",
                exe="C:\\Program Files\\Google\\Chrome\\chrome.exe",
                username="Abhi",
                cpu_percent=4.2,
                memory_bytes=262144000,  # 250 MB
                memory_percent=1.6,
                status="running",
                create_time=time.time() - 3500,
                verified=True,
            ),
            ProcessInfo(
                pid=2001,
                name="code.exe",
                exe="C:\\Program Files\\VSCode\\Code.exe",
                username="Abhi",
                cpu_percent=28.4,
                memory_bytes=1073741824,  # 1 GB
                memory_percent=6.5,
                status="running",
                create_time=time.time() - 7200,
                verified=True,
            ),
            ProcessInfo(
                pid=3001,
                name="python.exe",
                exe="C:\\Python312\\python.exe",
                username="Abhi",
                cpu_percent=8.1,
                memory_bytes=134217728,  # 128 MB
                memory_percent=0.8,
                status="running",
                create_time=time.time() - 1200,
                verified=True,
            ),
            ProcessInfo(
                pid=4,
                name="System",
                exe=None,
                username="SYSTEM",
                cpu_percent=1.2,
                memory_bytes=67108864,  # 64 MB
                memory_percent=0.4,
                status="running",
                create_time=time.time() - 86400,
                verified=True,
            ),
        ]
        self.should_fail_enumeration = False
        self.should_timeout = False
        self.should_deny_access = False
        self.nonexistent_pids: set[int] = set()

    async def get_all_processes(self) -> list[ProcessInfo]:
        if self.should_timeout:
            raise ProcessMonitorTimeoutError("Fake process enumeration timed out")
        if self.should_deny_access:
            raise ProcessAccessDeniedError("Fake permission denied for process enumeration")
        if self.should_fail_enumeration:
            raise ProcessEnumerationFailedError("Fake process enumeration failed")
        return [p.model_copy() for p in self.processes]

    async def count_processes(self) -> int:
        if self.should_fail_enumeration:
            raise ProcessEnumerationFailedError("Fake process count failed")
        return len(self.processes)

    async def process_exists(self, pid: int) -> bool:
        if pid in self.nonexistent_pids:
            return False
        return any(p.pid == pid for p in self.processes)
