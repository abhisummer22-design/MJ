"""System resource metrics providers for Windows psutil and deterministic unit test fakes."""

import asyncio
import os
import time
from abc import ABC, abstractmethod
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.overview.errors import (
    CpuMetricUnavailableError,
    MemoryMetricUnavailableError,
)
from mj.tools.system.overview.models import DiskOverview

logger = get_logger("mj.tools.system.overview.provider")


class BaseSystemResourceProvider(ABC):
    """Abstract provider for hardware and OS resource metrics."""

    @abstractmethod
    async def get_cpu_metrics(self) -> tuple[float, int, int | None]:
        """Return (cpu_percent, logical_cores, physical_cores)."""

    @abstractmethod
    async def get_memory_metrics(self) -> tuple[int, int, int, float]:
        """Return (total_bytes, used_bytes, available_bytes, percent)."""

    @abstractmethod
    async def get_uptime_seconds(self) -> float | None:
        """Return system uptime in seconds if available."""

    @abstractmethod
    async def get_disk_metrics(self) -> DiskOverview | None:
        """Return primary system drive storage metrics if supported."""


class WindowsSystemResourceProvider(BaseSystemResourceProvider):
    """Native Windows resource metrics provider utilizing psutil and Win32 APIs."""

    def _get_psutil(self) -> Any:
        try:
            import psutil
            return psutil
        except ImportError as err:
            raise CpuMetricUnavailableError("psutil library is required for Windows system metrics") from err

    async def get_cpu_metrics(self) -> tuple[float, int, int | None]:
        psutil = self._get_psutil()

        def _read_cpu() -> tuple[float, int, int | None]:
            # Sample system CPU percent
            cpu_pct = psutil.cpu_percent(interval=None)
            log_cores = psutil.cpu_count(logical=True) or os.cpu_count() or 1
            phys_cores = psutil.cpu_count(logical=False)
            return round(float(cpu_pct), 1), log_cores, phys_cores

        try:
            return await asyncio.to_thread(_read_cpu)
        except Exception as err:
            logger.error(f"Failed to read Windows CPU metrics: {err}")
            raise CpuMetricUnavailableError(f"Failed to read CPU metrics: {err}") from err

    async def get_memory_metrics(self) -> tuple[int, int, int, float]:
        psutil = self._get_psutil()

        def _read_mem() -> tuple[int, int, int, float]:
            vm = psutil.virtual_memory()
            return int(vm.total), int(vm.used), int(vm.available), round(float(vm.percent), 1)

        try:
            return await asyncio.to_thread(_read_mem)
        except Exception as err:
            logger.error(f"Failed to read Windows Memory metrics: {err}")
            raise MemoryMetricUnavailableError(f"Failed to read Memory metrics: {err}") from err

    async def get_uptime_seconds(self) -> float | None:
        try:
            psutil = self._get_psutil()
            boot_time = await asyncio.to_thread(psutil.boot_time)
            uptime = time.time() - boot_time
            return max(0.0, float(uptime))
        except Exception as err:
            logger.debug(f"Unable to query system boot time: {err}")
            return None

    async def get_disk_metrics(self) -> DiskOverview | None:
        try:
            psutil = self._get_psutil()
            # Primary drive: C: on Windows, or root
            drive = os.environ.get("SystemDrive", "C:")
            if not drive.endswith("\\"):
                drive += "\\"

            def _read_disk() -> DiskOverview:
                usage = psutil.disk_usage(drive)
                return DiskOverview(
                    total_bytes=int(usage.total),
                    used_bytes=int(usage.used),
                    free_bytes=int(usage.free),
                    percent=round(float(usage.percent), 1),
                    mount_point=drive,
                )

            return await asyncio.to_thread(_read_disk)
        except Exception as err:
            logger.debug(f"Unable to query system disk usage: {err}")
            return None


class FakeSystemResourceProvider(BaseSystemResourceProvider):
    """Deterministic fake provider for unit and regression testing."""

    def __init__(
        self,
        cpu_percent: float = 24.5,
        logical_cores: int = 8,
        physical_cores: int | None = 4,
        total_memory: int = 34359738368,  # 32 GB
        used_memory: int = 17179869184,   # 16 GB
        available_memory: int = 17179869184,
        memory_percent: float = 50.0,
        uptime_seconds: float | None = 184200.0,
        disk_overview: DiskOverview | None = None,
    ) -> None:
        self.cpu_percent = cpu_percent
        self.logical_cores = logical_cores
        self.physical_cores = physical_cores
        self.total_memory = total_memory
        self.used_memory = used_memory
        self.available_memory = available_memory
        self.memory_percent = memory_percent
        self.uptime_seconds = uptime_seconds
        self.disk_overview = disk_overview or DiskOverview(
            total_bytes=512000000000,
            used_bytes=256000000000,
            free_bytes=256000000000,
            percent=50.0,
            mount_point="C:\\",
        )
        self.should_fail_cpu = False
        self.should_fail_memory = False

    async def get_cpu_metrics(self) -> tuple[float, int, int | None]:
        if self.should_fail_cpu:
            raise CpuMetricUnavailableError("Fake CPU failure")
        return self.cpu_percent, self.logical_cores, self.physical_cores

    async def get_memory_metrics(self) -> tuple[int, int, int, float]:
        if self.should_fail_memory:
            raise MemoryMetricUnavailableError("Fake Memory failure")
        return self.total_memory, self.used_memory, self.available_memory, self.memory_percent

    async def get_uptime_seconds(self) -> float | None:
        return self.uptime_seconds

    async def get_disk_metrics(self) -> DiskOverview | None:
        return self.disk_overview
