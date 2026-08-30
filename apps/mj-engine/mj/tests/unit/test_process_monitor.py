"""Unit and security tests for Windows Process Monitoring (Phase 2.9)."""

import asyncio
import time
import pytest

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.system.processes.errors import (
    ProcessAccessDeniedError,
    ProcessEnumerationFailedError,
    ProcessLimitInvalidError,
    ProcessMonitorTimeoutError,
    ProcessQueryInvalidError,
)
from mj.tools.system.processes.models import (
    ProcessAction,
    ProcessInfo,
    ProcessMonitorArgs,
    ProcessSortBy,
)
from mj.tools.system.processes.provider import FakeProcessProvider
from mj.tools.system.processes.ranking import filter_processes, rank_processes
from mj.tools.system.processes.service import ProcessMonitorService
from mj.tools.system.processes.verifier import ProcessResultVerifier
from mj.tools.system.process_monitor import (
    GetProcessesTool,
    ListProcessesTool,
    ProcessMonitorTool,
)


@pytest.fixture
def fake_processes() -> list[ProcessInfo]:
    return [
        ProcessInfo(
            pid=101,
            name="chrome.exe",
            exe="C:\\Program Files\\Google\\Chrome\\chrome.exe",
            username="Tester",
            cpu_percent=15.0,
            memory_bytes=500000000,
            memory_percent=3.0,
            status="running",
            create_time=1000.0,
            verified=True,
        ),
        ProcessInfo(
            pid=102,
            name="code.exe",
            exe="C:\\VSCode\\Code.exe",
            username="Tester",
            cpu_percent=35.0,
            memory_bytes=1200000000,
            memory_percent=7.5,
            status="running",
            create_time=2000.0,
            verified=True,
        ),
        ProcessInfo(
            pid=103,
            name="python.exe",
            exe="C:\\Python\\python.exe",
            username="Tester",
            cpu_percent=5.0,
            memory_bytes=200000000,
            memory_percent=1.2,
            status="running",
            create_time=3000.0,
            verified=True,
        ),
        ProcessInfo(
            pid=104,
            name="notepad.exe",
            exe="C:\\Windows\\notepad.exe",
            username="Tester",
            cpu_percent=0.0,
            memory_bytes=50000000,
            memory_percent=0.3,
            status="running",
            create_time=4000.0,
            verified=True,
        ),
    ]


@pytest.fixture
def fake_provider(fake_processes: list[ProcessInfo]) -> FakeProcessProvider:
    return FakeProcessProvider(processes=fake_processes)


@pytest.fixture
def process_service(fake_provider: FakeProcessProvider) -> ProcessMonitorService:
    return ProcessMonitorService(provider=fake_provider, cache_ttl_seconds=0.0)


@pytest.fixture
def process_tool(process_service: ProcessMonitorService) -> ProcessMonitorTool:
    return ProcessMonitorTool(service=process_service)


@pytest.fixture
def exec_context() -> ExecutionContext:
    return ExecutionContext(
        request_id="req_proc_test",
        session_id="session_proc_test",
        task_id="task_proc_test",
    )


# ==========================================
# 1. Enumeration Tests
# ==========================================

@pytest.mark.asyncio
async def test_process_list_returns_records(process_service: ProcessMonitorService):
    res = await process_service.execute_action(action=ProcessAction.LIST)
    assert res.status == "COMPLETED"
    assert res.returned_count == 4
    assert len(res.results) == 4
    assert res.total_processes == 4


@pytest.mark.asyncio
async def test_process_list_empty():
    provider = FakeProcessProvider(processes=[])
    service = ProcessMonitorService(provider=provider, cache_ttl_seconds=0.0)
    res = await service.execute_action(action=ProcessAction.LIST)
    assert res.status == "COMPLETED"
    assert res.returned_count == 0
    assert len(res.results) == 0


@pytest.mark.asyncio
async def test_provider_failure(fake_provider: FakeProcessProvider, process_service: ProcessMonitorService):
    fake_provider.should_fail_enumeration = True
    with pytest.raises(ProcessEnumerationFailedError):
        await process_service.execute_action(action=ProcessAction.LIST)


@pytest.mark.asyncio
async def test_provider_access_denied(fake_provider: FakeProcessProvider, process_service: ProcessMonitorService):
    fake_provider.should_deny_access = True
    with pytest.raises(ProcessAccessDeniedError):
        await process_service.execute_action(action=ProcessAction.LIST)


@pytest.mark.asyncio
async def test_process_disappears_during_verification(
    fake_provider: FakeProcessProvider, process_service: ProcessMonitorService
):
    # Mark PID 102 as nonexistent during verification check
    fake_provider.nonexistent_pids.add(102)
    res = await process_service.execute_action(action=ProcessAction.LIST)
    assert res.status == "COMPLETED"
    # Overall verified should be False because PID 102 disappeared
    assert res.verified is False
    # Check that PID 102 has verified=False
    p102 = next(p for p in res.results if p.pid == 102)
    assert p102.verified is False


# ==========================================
# 2. Search & Filtering Tests
# ==========================================

def test_filter_exact_name(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, query="chrome.exe")
    assert len(res) == 1
    assert res[0].pid == 101


def test_filter_exe_stem(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, query="chrome")
    assert len(res) == 1
    assert res[0].pid == 101


def test_filter_case_insensitive(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, query="CHROME.EXE")
    assert len(res) == 1
    assert res[0].pid == 101


def test_filter_partial_match(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, query="notep")
    assert len(res) == 1
    assert res[0].name == "notepad.exe"


def test_filter_no_match(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, query="nonexistent_xyz_123")
    assert len(res) == 0


def test_filter_by_pid(fake_processes: list[ProcessInfo]):
    res = filter_processes(fake_processes, pid=103)
    assert len(res) == 1
    assert res[0].name == "python.exe"


# ==========================================
# 3. Ranking Tests
# ==========================================

def test_rank_cpu_descending(fake_processes: list[ProcessInfo]):
    ranked = rank_processes(fake_processes, sort_by=ProcessSortBy.CPU)
    assert [p.pid for p in ranked] == [102, 101, 103, 104]  # 35%, 15%, 5%, 0%


def test_rank_memory_descending(fake_processes: list[ProcessInfo]):
    ranked = rank_processes(fake_processes, sort_by=ProcessSortBy.MEMORY)
    assert [p.pid for p in ranked] == [102, 101, 103, 104]  # 1.2GB, 500MB, 200MB, 50MB


def test_rank_name_ascending(fake_processes: list[ProcessInfo]):
    ranked = rank_processes(fake_processes, sort_by=ProcessSortBy.NAME)
    assert [p.name for p in ranked] == ["chrome.exe", "code.exe", "notepad.exe", "python.exe"]


def test_rank_pid_ascending(fake_processes: list[ProcessInfo]):
    ranked = rank_processes(fake_processes, sort_by=ProcessSortBy.PID)
    assert [p.pid for p in ranked] == [101, 102, 103, 104]


def test_rank_limit_applied(fake_processes: list[ProcessInfo]):
    ranked = rank_processes(fake_processes, sort_by=ProcessSortBy.CPU, limit=2)
    assert len(ranked) == 2
    assert ranked[0].pid == 102
    assert ranked[1].pid == 101


# ==========================================
# 4. Action Specific Tests
# ==========================================

@pytest.mark.asyncio
async def test_top_cpu_action(process_service: ProcessMonitorService):
    res = await process_service.execute_action(action=ProcessAction.TOP_CPU, limit=2)
    assert res.action == "top_cpu"
    assert len(res.results) == 2
    assert res.results[0].pid == 102  # highest CPU (35.0%)


@pytest.mark.asyncio
async def test_top_memory_action(process_service: ProcessMonitorService):
    res = await process_service.execute_action(action=ProcessAction.TOP_MEMORY, limit=2)
    assert res.action == "top_memory"
    assert len(res.results) == 2
    assert res.results[0].pid == 102  # highest Memory (1.2GB)


@pytest.mark.asyncio
async def test_count_action(process_service: ProcessMonitorService):
    res = await process_service.execute_action(action=ProcessAction.COUNT)
    assert res.action == "count"
    assert res.count == 4


@pytest.mark.asyncio
async def test_find_action(process_service: ProcessMonitorService):
    res = await process_service.execute_action(action=ProcessAction.FIND, query="code")
    assert res.action == "find"
    assert len(res.results) == 1
    assert res.results[0].name == "code.exe"


# ==========================================
# 5. Tool Validation & Error Handling
# ==========================================

@pytest.mark.asyncio
async def test_tool_execution(process_tool: ProcessMonitorTool, exec_context: ExecutionContext):
    out = await process_tool.execute(exec_context, {"action": "top_cpu", "limit": 3})
    assert out["action"] == "top_cpu"
    assert len(out["results"]) == 3
    assert out["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_tool_invalid_action(process_tool: ProcessMonitorTool, exec_context: ExecutionContext):
    with pytest.raises(ToolArgumentInvalidError):
        await process_tool.execute(exec_context, {"action": "kill_everything"})


@pytest.mark.asyncio
async def test_tool_invalid_limit(process_tool: ProcessMonitorTool, exec_context: ExecutionContext):
    with pytest.raises(ToolArgumentInvalidError):
        await process_tool.execute(exec_context, {"action": "list", "limit": 999})


@pytest.mark.asyncio
async def test_tool_find_missing_query(process_tool: ProcessMonitorTool, exec_context: ExecutionContext):
    with pytest.raises(ToolArgumentInvalidError):
        await process_tool.execute(exec_context, {"action": "find"})


# ==========================================
# 6. Security Tests (Strict Read-Only)
# ==========================================

def test_tool_is_strictly_read_only(process_tool: ProcessMonitorTool):
    assert process_tool.risk_level == RiskLevel.LOW
    assert process_tool.side_effect == SideEffectType.READ_ONLY


def test_tool_has_no_mutation_methods(process_tool: ProcessMonitorTool, process_service: ProcessMonitorService):
    prohibited = [
        "kill",
        "terminate",
        "suspend",
        "resume",
        "priority",
        "restart",
        "start",
        "exec",
        "eval",
        "run_shell",
        "powershell",
    ]
    for attr in prohibited:
        assert not hasattr(process_tool, attr)
        assert not hasattr(process_service, attr)
        assert not hasattr(process_service.provider, attr)


# ==========================================
# 7. Timeout & Cancellation
# ==========================================

@pytest.mark.asyncio
async def test_service_timeout(fake_provider: FakeProcessProvider):
    fake_provider.should_timeout = True
    service = ProcessMonitorService(provider=fake_provider, cache_ttl_seconds=0.0)
    with pytest.raises(ProcessMonitorTimeoutError):
        await service.execute_action(action=ProcessAction.LIST)


@pytest.mark.asyncio
async def test_tool_timeout_handling(fake_provider: FakeProcessProvider, exec_context: ExecutionContext):
    fake_provider.should_timeout = True
    service = ProcessMonitorService(provider=fake_provider, cache_ttl_seconds=0.0)
    tool = ProcessMonitorTool(service=service)
    with pytest.raises(ToolExecutionFailedError) as exc_info:
        await tool.execute(exec_context, {"action": "list"})
    assert "timed out" in str(exc_info.value).lower()
