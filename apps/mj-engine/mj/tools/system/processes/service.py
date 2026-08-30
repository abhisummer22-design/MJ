"""High-level Process Monitoring Service managing enumeration, filtering, ranking, and verification."""

import asyncio
import time
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.processes.errors import (
    ProcessLimitInvalidError,
    ProcessMonitorTimeoutError,
    ProcessQueryInvalidError,
)
from mj.tools.system.processes.models import (
    ProcessAction,
    ProcessInfo,
    ProcessMonitorResultData,
    ProcessSortBy,
)
from mj.tools.system.processes.provider import (
    BaseProcessProvider,
    WindowsProcessProvider,
)
from mj.tools.system.processes.ranking import filter_processes, rank_processes
from mj.tools.system.processes.verifier import ProcessResultVerifier

logger = get_logger("mj.tools.system.processes.service")


class ProcessMonitorService:
    """Service coordinating process snapshot collection, filtering, ranking, and verification."""

    def __init__(
        self,
        provider: BaseProcessProvider | None = None,
        cache_ttl_seconds: float = 1.0,
    ) -> None:
        self.provider = provider or WindowsProcessProvider()
        self.verifier = ProcessResultVerifier(self.provider)
        self.cache_ttl_seconds = cache_ttl_seconds

        self._cached_snapshot: list[ProcessInfo] | None = None
        self._cached_timestamp: float = 0.0
        self._lock = asyncio.Lock()

    async def _get_fresh_or_cached_processes(self, force_refresh: bool = False) -> list[ProcessInfo]:
        """Retrieve process list from short-lived snapshot cache or fresh scan."""
        now = time.monotonic()
        async with self._lock:
            if (
                not force_refresh
                and self._cached_snapshot is not None
                and (now - self._cached_timestamp) < self.cache_ttl_seconds
            ):
                return [p.model_copy() for p in self._cached_snapshot]

            snapshot = await self.provider.get_all_processes()
            self._cached_snapshot = snapshot
            self._cached_timestamp = time.monotonic()
            return [p.model_copy() for p in snapshot]

    async def execute_action(
        self,
        action: str | ProcessAction = ProcessAction.LIST,
        query: str | None = None,
        sort_by: str | ProcessSortBy = ProcessSortBy.CPU,
        limit: int = 20,
        pid: int | None = None,
        timeout_seconds: float = 20.0,
        force_refresh: bool = False,
    ) -> ProcessMonitorResultData:
        """Execute structured process monitoring action within bounded timeout."""
        start_time = time.perf_counter()

        # Normalize enum/strings
        action_enum = ProcessAction(action.value if hasattr(action, "value") else str(action).lower())
        sort_enum = ProcessSortBy(sort_by.value if hasattr(sort_by, "value") else str(sort_by).lower())

        if limit < 1 or limit > 100:
            raise ProcessLimitInvalidError(f"Process limit must be between 1 and 100 (got {limit})")

        try:
            return await asyncio.wait_for(
                self._execute_internal(
                    action=action_enum,
                    query=query,
                    sort_by=sort_enum,
                    limit=limit,
                    pid=pid,
                    force_refresh=force_refresh,
                    start_time=start_time,
                ),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError as err:
            logger.error(f"Process monitoring action '{action_enum.value}' timed out after {timeout_seconds}s")
            raise ProcessMonitorTimeoutError(
                f"Process monitoring timed out after {timeout_seconds}s"
            ) from err

    async def _execute_internal(
        self,
        action: ProcessAction,
        query: str | None,
        sort_by: ProcessSortBy,
        limit: int,
        pid: int | None,
        force_refresh: bool,
        start_time: float,
    ) -> ProcessMonitorResultData:
        # Fast path for count action
        if action == ProcessAction.COUNT and not query and pid is None:
            count_val = await self.provider.count_processes()
            duration = (time.perf_counter() - start_time) * 1000.0
            return ProcessMonitorResultData(
                action=action.value,
                query=None,
                sort_by=sort_by.value,
                limit=limit,
                total_processes=count_val,
                returned_count=0,
                results=[],
                count=count_val,
                status="COMPLETED",
                verified=True,
                duration_ms=round(duration, 2),
            )

        all_procs = await self._get_fresh_or_cached_processes(force_refresh=force_refresh)
        total_count = len(all_procs)

        # Action-specific routing
        if action == ProcessAction.TOP_CPU:
            ranked = rank_processes(all_procs, sort_by=ProcessSortBy.CPU, limit=limit)
        elif action == ProcessAction.TOP_MEMORY:
            ranked = rank_processes(all_procs, sort_by=ProcessSortBy.MEMORY, limit=limit)
        elif action == ProcessAction.FIND:
            filtered = filter_processes(all_procs, query=query, pid=pid)
            ranked = rank_processes(filtered, sort_by=sort_by, limit=limit)
        elif action == ProcessAction.COUNT:
            filtered = filter_processes(all_procs, query=query, pid=pid) if (query or pid is not None) else all_procs
            duration = (time.perf_counter() - start_time) * 1000.0
            return ProcessMonitorResultData(
                action=action.value,
                query=query,
                sort_by=sort_by.value,
                limit=limit,
                total_processes=total_count,
                returned_count=len(filtered),
                results=[],
                count=len(filtered),
                status="COMPLETED",
                verified=True,
                duration_ms=round(duration, 2),
            )
        else:  # LIST
            if query or pid is not None:
                all_procs = filter_processes(all_procs, query=query, pid=pid)
            ranked = rank_processes(all_procs, sort_by=sort_by, limit=limit)

        # Verification step
        verified_results, all_verified = await self.verifier.verify_results(ranked)
        duration = (time.perf_counter() - start_time) * 1000.0

        return ProcessMonitorResultData(
            action=action.value,
            query=query,
            sort_by=sort_by.value,
            limit=limit,
            total_processes=total_count,
            returned_count=len(verified_results),
            results=verified_results,
            count=len(verified_results) if action == ProcessAction.FIND else None,
            status="COMPLETED",
            verified=all_verified,
            duration_ms=round(duration, 2),
        )
