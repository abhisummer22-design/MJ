"""Real Windows manual tests for Process Monitoring (Phase 2.9)."""

import sys
import pytest

from mj.tools.system.processes.models import ProcessAction, ProcessSortBy
from mj.tools.system.processes.service import ProcessMonitorService
from mj.tools.system.process_monitor import ProcessMonitorTool
from mj.execution.models import ExecutionContext


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual tests")
class TestWindowsManualProcessMonitor:
    """Manual verification test suite running directly against Windows host."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = ProcessMonitorService()
        self.tool = ProcessMonitorTool(service=self.service)
        self.ctx = ExecutionContext(
            request_id="req_win_proc_manual",
            session_id="session_win_proc_manual",
            task_id="task_win_proc_manual",
        )

    @pytest.mark.asyncio
    async def test_manual_list_processes(self):
        """Test 1 — List: Running processes returned accurately."""
        res = await self.service.execute_action(action=ProcessAction.LIST, limit=20)
        assert res.status == "COMPLETED"
        assert len(res.results) > 0
        assert res.total_processes > 0
        assert res.verified is True
        print(f"\n[Test 1 List] Total processes: {res.total_processes}, Returned: {len(res.results)}")
        for p in res.results[:3]:
            print(f"  PID: {p.pid} | Name: {p.name} | CPU: {p.cpu_percent}% | RAM: {p.memory_bytes // 1048576}MB")

    @pytest.mark.asyncio
    async def test_manual_top_cpu(self):
        """Test 2 — Top CPU: Top CPU processes ranked descending."""
        res = await self.service.execute_action(action=ProcessAction.TOP_CPU, limit=5)
        assert res.status == "COMPLETED"
        assert len(res.results) <= 5
        print(f"\n[Test 2 Top CPU] Returned: {len(res.results)}")
        for p in res.results:
            print(f"  PID: {p.pid} | Name: {p.name} | CPU: {p.cpu_percent}%")

    @pytest.mark.asyncio
    async def test_manual_top_memory(self):
        """Test 3 — Top Memory: Top RAM consuming processes."""
        res = await self.service.execute_action(action=ProcessAction.TOP_MEMORY, limit=5)
        assert res.status == "COMPLETED"
        assert len(res.results) <= 5
        print(f"\n[Test 3 Top Memory] Returned: {len(res.results)}")
        for p in res.results:
            print(f"  PID: {p.pid} | Name: {p.name} | RAM: {p.memory_bytes // 1048576}MB ({p.memory_percent}%)")

    @pytest.mark.asyncio
    async def test_manual_find_process(self):
        """Test 4 — Find: Search for common Windows process (e.g. svchost or explorer or python)."""
        res = await self.service.execute_action(action=ProcessAction.FIND, query="python")
        assert res.status == "COMPLETED"
        print(f"\n[Test 4 Find 'python'] Matches: {len(res.results)}")
        for p in res.results[:3]:
            print(f"  PID: {p.pid} | Name: {p.name}")

    @pytest.mark.asyncio
    async def test_manual_count_processes(self):
        """Test 5 — Count: Return actual observed process count."""
        res = await self.service.execute_action(action=ProcessAction.COUNT)
        assert res.status == "COMPLETED"
        assert res.count is not None
        assert res.count > 0
        print(f"\n[Test 5 Count] Observed running processes count: {res.count}")

    @pytest.mark.asyncio
    async def test_manual_nonexistent_process(self):
        """Test 6 — Nonexistent Process: Graceful empty result for unknown query."""
        res = await self.service.execute_action(action=ProcessAction.FIND, query="xyz_process_123_nonexistent")
        assert res.status == "COMPLETED"
        assert len(res.results) == 0
        print(f"\n[Test 6 Nonexistent] Matches found: {len(res.results)} (as expected)")
