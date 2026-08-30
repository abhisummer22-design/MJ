"""Unit and security tests for Windows Task Manager & System Overview (Phase 2.10)."""

import pytest

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.system.overview.errors import (
    CpuMetricUnavailableError,
    MemoryMetricUnavailableError,
    SystemOverviewError,
    SystemOverviewTimeoutError,
)
from mj.tools.system.overview.health import (
    HealthClassifier,
    HealthThresholds,
    format_uptime,
)
from mj.tools.system.overview.models import (
    HealthStatus,
    OverviewAction,
    SystemOverviewArgs,
)
from mj.tools.system.overview.provider import FakeSystemResourceProvider
from mj.tools.system.overview.service import SystemOverviewService
from mj.tools.system.overview.verifier import SystemOverviewVerifier
from mj.tools.system.system_overview import (
    GetOverviewTool,
    GetResourceOverviewTool,
    SystemOverviewTool,
)
from mj.tools.system.processes.models import ProcessInfo
from mj.tools.system.processes.provider import FakeProcessProvider
from mj.tools.system.processes.service import ProcessMonitorService


@pytest.fixture
def fake_processes() -> list[ProcessInfo]:
    return [
        ProcessInfo(
            pid=101,
            name="chrome.exe",
            cpu_percent=18.0,
            memory_bytes=800000000,
            memory_percent=4.5,
            status="running",
            verified=True,
        ),
        ProcessInfo(
            pid=102,
            name="code.exe",
            cpu_percent=32.0,
            memory_bytes=1500000000,
            memory_percent=8.2,
            status="running",
            verified=True,
        ),
        ProcessInfo(
            pid=103,
            name="system.exe",
            cpu_percent=2.0,
            memory_bytes=100000000,
            memory_percent=0.5,
            status="running",
            verified=True,
        ),
    ]


@pytest.fixture
def resource_provider() -> FakeSystemResourceProvider:
    return FakeSystemResourceProvider(
        cpu_percent=25.0,
        logical_cores=8,
        physical_cores=4,
        total_memory=16000000000,
        used_memory=8000000000,
        available_memory=8000000000,
        memory_percent=50.0,
        uptime_seconds=90000.0,
    )


@pytest.fixture
def process_service(fake_processes: list[ProcessInfo]) -> ProcessMonitorService:
    provider = FakeProcessProvider(processes=fake_processes)
    return ProcessMonitorService(provider=provider, cache_ttl_seconds=0.0)


@pytest.fixture
def overview_service(
    resource_provider: FakeSystemResourceProvider,
    process_service: ProcessMonitorService,
) -> SystemOverviewService:
    return SystemOverviewService(
        resource_provider=resource_provider,
        process_service=process_service,
    )


@pytest.fixture
def overview_tool(overview_service: SystemOverviewService) -> SystemOverviewTool:
    return SystemOverviewTool(service=overview_service)


@pytest.fixture
def exec_context() -> ExecutionContext:
    return ExecutionContext(
        request_id="req_ov_test",
        session_id="session_ov_test",
        task_id="task_ov_test",
    )


# ==========================================
# 1. CPU & Memory Metric Tests
# ==========================================

@pytest.mark.asyncio
async def test_cpu_metrics_valid(overview_service: SystemOverviewService):
    res = await overview_service.execute_action(action=OverviewAction.CPU)
    assert res.status == "COMPLETED"
    assert res.cpu_percent == 25.0
    assert res.cpu_cores_logical == 8
    assert res.cpu_cores_physical == 4
    assert len(res.top_cpu_processes) > 0


@pytest.mark.asyncio
async def test_memory_metrics_valid(overview_service: SystemOverviewService):
    res = await overview_service.execute_action(action=OverviewAction.MEMORY)
    assert res.status == "COMPLETED"
    assert res.memory_percent == 50.0
    assert res.memory_total_bytes == 16000000000
    assert res.memory_used_bytes == 8000000000
    assert res.memory_available_bytes == 8000000000
    assert len(res.top_memory_processes) > 0


@pytest.mark.asyncio
async def test_cpu_provider_failure(
    resource_provider: FakeSystemResourceProvider,
    overview_service: SystemOverviewService,
):
    resource_provider.should_fail_cpu = True
    with pytest.raises(SystemOverviewError):
        await overview_service.execute_action(action=OverviewAction.OVERVIEW)


@pytest.mark.asyncio
async def test_memory_provider_failure(
    resource_provider: FakeSystemResourceProvider,
    overview_service: SystemOverviewService,
):
    resource_provider.should_fail_memory = True
    with pytest.raises(SystemOverviewError):
        await overview_service.execute_action(action=OverviewAction.OVERVIEW)


# ==========================================
# 2. Process & Application Correlation Tests
# ==========================================

@pytest.mark.asyncio
async def test_process_count_and_ranking(overview_service: SystemOverviewService):
    res = await overview_service.execute_action(action=OverviewAction.OVERVIEW)
    assert res.process_count == 3
    assert len(res.top_cpu_processes) == 3
    # Top CPU should be code.exe (32%)
    assert res.top_cpu_processes[0].name == "code.exe"
    # Top RAM should be code.exe (1.5GB)
    assert res.top_memory_processes[0].name == "code.exe"


@pytest.mark.asyncio
async def test_running_application_correlation(overview_service: SystemOverviewService):
    res = await overview_service.execute_action(action=OverviewAction.OVERVIEW)
    # Check that running applications list extracts clean capitalized application names
    assert "Chrome" in res.running_applications or "Code" in res.running_applications


# ==========================================
# 3. Health Classification Tests
# ==========================================

def test_health_classification_healthy():
    classifier = HealthClassifier()
    status, reasons = classifier.classify(cpu_percent=20.0, memory_percent=40.0)
    assert status == HealthStatus.HEALTHY
    assert len(reasons) == 2


def test_health_classification_moderate():
    classifier = HealthClassifier()
    status, reasons = classifier.classify(cpu_percent=55.0, memory_percent=40.0)
    assert status == HealthStatus.MODERATE_LOAD

    status2, reasons2 = classifier.classify(cpu_percent=30.0, memory_percent=65.0)
    assert status2 == HealthStatus.MODERATE_LOAD


def test_health_classification_high():
    classifier = HealthClassifier()
    status, reasons = classifier.classify(cpu_percent=78.0, memory_percent=40.0)
    assert status == HealthStatus.HIGH_LOAD

    status2, reasons2 = classifier.classify(cpu_percent=30.0, memory_percent=82.0)
    assert status2 == HealthStatus.HIGH_LOAD


def test_health_classification_critical():
    classifier = HealthClassifier()
    status, reasons = classifier.classify(cpu_percent=92.0, memory_percent=40.0)
    assert status == HealthStatus.CRITICAL_LOAD

    status2, reasons2 = classifier.classify(cpu_percent=30.0, memory_percent=95.0)
    assert status2 == HealthStatus.CRITICAL_LOAD


def test_uptime_formatting():
    assert format_uptime(90060.0) == "1d 1h 1m"
    assert format_uptime(3660.0) == "1h 1m"
    assert format_uptime(120.0) == "2m"
    assert format_uptime(None) is None


# ==========================================
# 4. Tool Execution & Validation
# ==========================================

@pytest.mark.asyncio
async def test_tool_execute_overview(overview_tool: SystemOverviewTool, exec_context: ExecutionContext):
    out = await overview_tool.execute(exec_context, {"action": "overview", "top_process_limit": 5})
    assert out["action"] == "overview"
    assert out["status"] == "COMPLETED"
    assert out["verified"] is True
    assert "cpu_percent" in out
    assert "memory_percent" in out
    assert "health_status" in out


@pytest.mark.asyncio
async def test_tool_invalid_action(overview_tool: SystemOverviewTool, exec_context: ExecutionContext):
    with pytest.raises(ToolArgumentInvalidError):
        await overview_tool.execute(exec_context, {"action": "invalid_action_123"})


@pytest.mark.asyncio
async def test_tool_invalid_limit(overview_tool: SystemOverviewTool, exec_context: ExecutionContext):
    with pytest.raises(ToolArgumentInvalidError):
        await overview_tool.execute(exec_context, {"action": "overview", "top_process_limit": 999})


# ==========================================
# 5. Security & Read-Only Tests
# ==========================================

def test_tool_security_metadata(overview_tool: SystemOverviewTool):
    assert overview_tool.risk_level == RiskLevel.LOW
    assert overview_tool.side_effect == SideEffectType.READ_ONLY


def test_no_process_mutation_methods(
    overview_tool: SystemOverviewTool,
    overview_service: SystemOverviewService,
):
    prohibited = [
        "kill",
        "terminate",
        "suspend",
        "resume",
        "restart",
        "priority",
        "start",
        "run_shell",
        "powershell",
        "cmd",
        "eval",
        "exec",
    ]
    for attr in prohibited:
        assert not hasattr(overview_tool, attr)
        assert not hasattr(overview_service, attr)
        assert not hasattr(overview_service.resource_provider, attr)


# ==========================================
# 6. Verification & Timeout Tests
# ==========================================

def test_verifier_bounds():
    verifier = SystemOverviewVerifier()
    from mj.tools.system.overview.models import SystemOverviewResultData

    valid_data = SystemOverviewResultData(
        action="overview",
        cpu_percent=40.0,
        memory_percent=50.0,
        memory_total_bytes=1000,
        memory_used_bytes=500,
        memory_available_bytes=500,
        process_count=10,
        health_status=HealthStatus.HEALTHY,
        timestamp="2026-08-29T12:00:00+00:00",
    )
    assert verifier.verify(valid_data) is True

    # Invalid CPU
    invalid_cpu = valid_data.model_copy(update={"cpu_percent": 150.0})
    assert verifier.verify(invalid_cpu) is False


@pytest.mark.asyncio
async def test_service_timeout():
    class TimeoutResourceProvider(FakeSystemResourceProvider):
        async def get_cpu_metrics(self):
            import asyncio
            await asyncio.sleep(2.0)
            return 20.0, 8, 4

    service = SystemOverviewService(resource_provider=TimeoutResourceProvider())
    with pytest.raises(SystemOverviewTimeoutError):
        await service.execute_action(action=OverviewAction.OVERVIEW, timeout_seconds=0.01)
