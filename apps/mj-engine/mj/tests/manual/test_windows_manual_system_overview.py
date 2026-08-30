"""Real Windows manual tests for System Overview & Task Manager (Phase 2.10)."""

import sys
import pytest

from mj.tools.system.overview.models import OverviewAction
from mj.tools.system.overview.service import SystemOverviewService
from mj.tools.system.system_overview import SystemOverviewTool
from mj.execution.models import ExecutionContext


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual tests")
class TestWindowsManualSystemOverview:
    """Manual verification test suite running directly on Windows host."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = SystemOverviewService()
        self.tool = SystemOverviewTool(service=self.service)
        self.ctx = ExecutionContext(
            request_id="req_win_ov_manual",
            session_id="session_win_ov_manual",
            task_id="task_win_ov_manual",
        )

    @pytest.mark.asyncio
    async def test_manual_overview(self):
        """Test 1 — Full Overview: CPU, RAM, uptime, processes, health."""
        res = await self.service.execute_action(action=OverviewAction.OVERVIEW, include_disk=True)
        assert res.status == "COMPLETED"
        assert 0 <= res.cpu_percent <= 100
        assert 0 <= res.memory_percent <= 100
        assert res.process_count > 0
        assert res.verified is True
        print("\n[Test 1 Full System Overview]")
        print(f"  CPU: {res.cpu_percent}% ({res.cpu_cores_logical} logical cores)")
        print(f"  RAM: {res.memory_percent}% ({res.memory_used_bytes // 1073741824}GB used / {res.memory_total_bytes // 1073741824}GB total)")
        print(f"  Processes: {res.process_count}")
        print(f"  Uptime: {res.uptime_formatted} ({res.uptime_seconds:.0f}s)")
        print(f"  Health: {res.health_status.value} - {res.health_reasons}")
        if res.disk:
            print(f"  Disk ({res.disk.mount_point}): {res.disk.percent}% ({res.disk.used_bytes // 1073741824}GB used / {res.disk.total_bytes // 1073741824}GB total)")
        print(f"  Running Apps: {res.running_applications}")

    @pytest.mark.asyncio
    async def test_manual_cpu_summary(self):
        """Test 2 — CPU Summary: CPU % and top CPU consumers."""
        res = await self.service.execute_action(action=OverviewAction.CPU, top_process_limit=5)
        assert res.status == "COMPLETED"
        print(f"\n[Test 2 CPU Summary] CPU: {res.cpu_percent}%")
        for p in res.top_cpu_processes:
            print(f"  {p.name} (PID: {p.pid}): {p.cpu_percent}% CPU")

    @pytest.mark.asyncio
    async def test_manual_memory_summary(self):
        """Test 3 — RAM Summary: Memory % and top RAM consumers."""
        res = await self.service.execute_action(action=OverviewAction.MEMORY, top_process_limit=5)
        assert res.status == "COMPLETED"
        print(f"\n[Test 3 RAM Summary] RAM: {res.memory_percent}%")
        for p in res.top_memory_processes:
            print(f"  {p.name} (PID: {p.pid}): {p.memory_bytes // 1048576}MB ({p.memory_percent}%)")

    @pytest.mark.asyncio
    async def test_manual_health_summary(self):
        """Test 4 — Health Summary: Categorization of load."""
        res = await self.service.execute_action(action=OverviewAction.HEALTH)
        assert res.status == "COMPLETED"
        print(f"\n[Test 4 Health Summary] Status: {res.health_status.value}")
        print(f"  Factors: {res.health_reasons}")
