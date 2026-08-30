"""System Overview Service coordinating CPU, RAM, Process Monitor, and Health Classification (Phase 2.10)."""

import asyncio
import time
from typing import Any

from mj.core.logging import get_logger
from mj.domain.common import utc_now
from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.overview.errors import (
    SystemOverviewError,
    SystemOverviewTimeoutError,
)
from mj.tools.system.overview.health import HealthClassifier, format_uptime
from mj.tools.system.overview.models import (
    DiskOverview,
    HealthStatus,
    OverviewAction,
    SystemOverviewResultData,
)
from mj.tools.system.overview.provider import (
    BaseSystemResourceProvider,
    WindowsSystemResourceProvider,
)
from mj.tools.system.overview.verifier import SystemOverviewVerifier
from mj.tools.system.processes.models import ProcessAction, ProcessInfo
from mj.tools.system.processes.service import ProcessMonitorService

logger = get_logger("mj.tools.system.overview.service")


class SystemOverviewService:
    """Master orchestrator combining host resource metrics, process ranking, and health state."""

    def __init__(
        self,
        resource_provider: BaseSystemResourceProvider | None = None,
        process_service: ProcessMonitorService | None = None,
        health_classifier: HealthClassifier | None = None,
        app_discovery_service: ApplicationDiscoveryService | None = None,
    ) -> None:
        self.resource_provider = resource_provider or WindowsSystemResourceProvider()
        self.process_service = process_service or ProcessMonitorService()
        self.health_classifier = health_classifier or HealthClassifier()
        self.app_discovery_service = app_discovery_service
        self.verifier = SystemOverviewVerifier(classifier=self.health_classifier)

    async def get_overview(
        self,
        top_process_limit: int = 10,
        include_processes: bool = True,
        include_disk: bool = False,
        timeout_seconds: float = 5.0,
    ) -> SystemOverviewResultData:
        """Collect full system resource snapshot and classify health."""
        return await self.execute_action(
            action=OverviewAction.OVERVIEW,
            top_process_limit=top_process_limit,
            include_processes=include_processes,
            include_disk=include_disk,
            timeout_seconds=timeout_seconds,
        )

    async def execute_action(
        self,
        action: str | OverviewAction = OverviewAction.OVERVIEW,
        top_process_limit: int = 10,
        include_processes: bool = True,
        include_disk: bool = False,
        timeout_seconds: float = 20.0,
    ) -> SystemOverviewResultData:
        """Execute overview action within bounded timeout."""
        action_enum = OverviewAction(action.value if hasattr(action, "value") else str(action).lower())
        start_time = time.perf_counter()

        try:
            return await asyncio.wait_for(
                self._collect_snapshot(
                    action=action_enum,
                    top_process_limit=top_process_limit,
                    include_processes=include_processes,
                    include_disk=include_disk,
                    start_time=start_time,
                ),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError as err:
            logger.error(f"System overview collection timed out after {timeout_seconds}s")
            raise SystemOverviewTimeoutError(f"System overview timed out after {timeout_seconds}s") from err
        except Exception as err:
            logger.error(f"System overview collection failed: {err}")
            if isinstance(err, SystemOverviewError):
                raise
            raise SystemOverviewError(f"Failed to collect system overview: {err}") from err

    async def _collect_snapshot(
        self,
        action: OverviewAction,
        top_process_limit: int,
        include_processes: bool,
        include_disk: bool,
        start_time: float,
    ) -> SystemOverviewResultData:
        # 1. Parallel collection of CPU, Memory, Uptime, Disk, and Processes
        cpu_coro = self.resource_provider.get_cpu_metrics()
        mem_coro = self.resource_provider.get_memory_metrics()
        uptime_coro = self.resource_provider.get_uptime_seconds()
        disk_coro = self.resource_provider.get_disk_metrics() if include_disk else asyncio.sleep(0, result=None)

        # Process monitor tasks
        top_cpu_procs: list[ProcessInfo] = []
        top_mem_procs: list[ProcessInfo] = []
        process_count = 0

        # Execute resource queries concurrently
        (
            (cpu_pct, logical_cores, physical_cores),
            (mem_total, mem_used, mem_avail, mem_pct),
            uptime_sec,
            disk_info,
        ) = await asyncio.gather(cpu_coro, mem_coro, uptime_coro, disk_coro)

        # Process inspection via Phase 2.9 ProcessMonitorService
        if action in {OverviewAction.OVERVIEW, OverviewAction.CPU, OverviewAction.MEMORY, OverviewAction.PROCESS_COUNT, OverviewAction.HEALTH}:
            if include_processes and action in {OverviewAction.OVERVIEW, OverviewAction.CPU}:
                cpu_res = await self.process_service.execute_action(
                    action=ProcessAction.TOP_CPU,
                    limit=top_process_limit,
                )
                top_cpu_procs = cpu_res.results
                process_count = cpu_res.total_processes

            if include_processes and action in {OverviewAction.OVERVIEW, OverviewAction.MEMORY}:
                mem_res = await self.process_service.execute_action(
                    action=ProcessAction.TOP_MEMORY,
                    limit=top_process_limit,
                )
                top_mem_procs = mem_res.results
                if process_count == 0:
                    process_count = mem_res.total_processes

            if not include_processes or (not top_cpu_procs and not top_mem_procs):
                process_count = await self.process_service.provider.count_processes()

        # 2. Correlate running applications
        running_apps: list[str] = []
        seen_names: set[str] = set()
        for p in top_cpu_procs + top_mem_procs:
            base_name = p.name[:-4] if p.name.lower().endswith(".exe") else p.name
            clean_name = base_name.capitalize()
            if clean_name.lower() not in seen_names and not clean_name.startswith("Pid_"):
                seen_names.add(clean_name.lower())
                running_apps.append(clean_name)

        # 3. Deterministic Health Evaluation
        health_status, health_reasons = self.health_classifier.classify(
            cpu_percent=cpu_pct,
            memory_percent=mem_pct,
        )

        formatted_uptime = format_uptime(uptime_sec)
        duration = (time.perf_counter() - start_time) * 1000.0

        result = SystemOverviewResultData(
            action=action.value,
            cpu_percent=cpu_pct,
            cpu_cores_logical=logical_cores,
            cpu_cores_physical=physical_cores,
            memory_percent=mem_pct,
            memory_total_bytes=mem_total,
            memory_used_bytes=mem_used,
            memory_available_bytes=mem_avail,
            process_count=process_count,
            uptime_seconds=uptime_sec,
            uptime_formatted=formatted_uptime,
            health_status=health_status,
            health_reasons=health_reasons,
            disk=disk_info,
            top_cpu_processes=top_cpu_procs,
            top_memory_processes=top_mem_procs,
            running_applications=running_apps[:10],
            timestamp=utc_now().isoformat(),
            status="COMPLETED",
            verified=True,
            duration_ms=round(duration, 2),
        )

        result.verified = self.verifier.verify(result)
        return result
