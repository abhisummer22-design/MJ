import asyncio
import sys
from typing import Any

import pytest
from pydantic import BaseModel

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.system import (
    BaseSystemTool,
    BaseSystemVerifier,
    CapabilityRegistry,
    CapabilityState,
    DependencyStatus,
    FakeSystemAdapter,
    NotImplementedSystemError,
    PlatformType,
    SystemDependency,
    SystemOperationFailedError,
    SystemOperationTimeoutError,
    SystemStatusState,
    SystemToolErrorCode,
    SystemToolResult,
    UnsupportedPlatformError,
    WindowsAdapter,
)


class DummyArgs(BaseModel):
    """Test argument schema."""

    param: str = "default"


class ConcreteTestSystemTool(BaseSystemTool):
    """Concrete test tool subclassing BaseSystemTool."""

    name = "test.system_operation"
    description = "Test system tool implementation"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = DummyArgs
    default_timeout_seconds = 0.5

    async def _execute_system_action(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool,
    ) -> SystemToolResult:
        if arguments.get("param") == "raise_timeout":
            await asyncio.sleep(1.0)
        if arguments.get("param") == "raise_error":
            raise SystemOperationFailedError("Forced operation failure", tool_name=self.name)
        return await self.adapter.get_system_info()


# ==========================================
# 1. Platform Detection & Adapter Creation
# ==========================================


def test_windows_adapter_platform_detection():
    """WindowsAdapter identifies as 'windows' platform and detects win32 environment."""
    adapter = WindowsAdapter()
    assert adapter.get_platform() == PlatformType.WINDOWS.value
    # On Windows host, is_available() is True
    import sys

    assert adapter.is_available() == (sys.platform == "win32")


def test_unsupported_platform_error_handling():
    """Simulated unsupported platform raises UnsupportedPlatformError."""
    fake_adapter = FakeSystemAdapter(platform_name="solaris", is_available_flag=False)
    assert fake_adapter.get_platform() == "solaris"
    assert fake_adapter.is_available() is False

    status = fake_adapter.get_status()
    assert status.status == SystemStatusState.UNAVAILABLE
    assert status.available is False

    with pytest.raises(UnsupportedPlatformError) as exc_info:
        asyncio.run(fake_adapter.get_system_info())
    assert "solaris" in str(exc_info.value)
    assert exc_info.value.error_code == SystemToolErrorCode.UNSUPPORTED_PLATFORM


# ==========================================
# 2. Dynamic Dependency Detection
# ==========================================


def test_dynamic_dependency_detection_safe_import():
    """WindowsAdapter checks dependencies dynamically without crashing if missing."""
    adapter = WindowsAdapter()
    deps = adapter.check_dependencies(force_refresh=True)

    assert "psutil" in deps
    assert "pyautogui" in deps
    assert "pywin32" in deps

    for dep in deps.values():
        assert isinstance(dep, SystemDependency)
        assert dep.status in {DependencyStatus.AVAILABLE, DependencyStatus.MISSING}
        assert isinstance(dep.available, bool)


def test_system_status_degraded_when_dependencies_missing():
    """When optional dependencies are missing, overall status reports DEGRADED rather than crash."""
    mock_deps = {
        "psutil": SystemDependency(
            name="psutil", available=False, status=DependencyStatus.MISSING, error="Not installed"
        ),
        "pyautogui": SystemDependency(
            name="pyautogui", available=False, status=DependencyStatus.MISSING, error="Not installed"
        ),
        "pywin32": SystemDependency(
            name="pywin32", available=False, status=DependencyStatus.MISSING, error="Not installed"
        ),
    }
    fake_adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True, dependencies=mock_deps)
    status = fake_adapter.get_status()

    assert status.status == SystemStatusState.DEGRADED
    assert status.available is True
    assert status.dependencies["psutil"] == "missing"


def test_system_status_ready_when_all_dependencies_available():
    """When all dependencies are available, status reports READY."""
    mock_deps = {
        "psutil": SystemDependency(name="psutil", available=True, status=DependencyStatus.AVAILABLE),
        "pyautogui": SystemDependency(name="pyautogui", available=True, status=DependencyStatus.AVAILABLE),
        "pywin32": SystemDependency(name="pywin32", available=True, status=DependencyStatus.AVAILABLE),
    }
    fake_adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True, dependencies=mock_deps)
    status = fake_adapter.get_status()

    assert status.status == SystemStatusState.READY
    assert status.available is True


# ==========================================
# 3. Capability Registry & Discovery
# ==========================================


def test_capability_registry_default_roadmap():
    """CapabilityRegistry initializes roadmap with applications, filesystem, file_search, and audio enabled."""
    reg = CapabilityRegistry()
    caps = reg.get_capabilities()

    assert caps["applications"].available is True
    assert caps["applications"].state == CapabilityState.AVAILABLE

    assert caps["filesystem"].available is True
    assert caps["filesystem"].state == CapabilityState.AVAILABLE

    assert caps["file_search"].available is True
    assert caps["file_search"].state == CapabilityState.AVAILABLE

    assert caps["audio"].available is True
    assert caps["audio"].state == CapabilityState.AVAILABLE

    assert caps["display"].available is True
    assert caps["display"].state == CapabilityState.AVAILABLE

    assert caps["processes"].available is True
    assert caps["processes"].state == CapabilityState.AVAILABLE

    assert caps["task_manager"].available is True
    assert caps["task_manager"].state == CapabilityState.AVAILABLE

    assert caps["windows"].available == (sys.platform == "win32")
    assert caps["windows"].state in (CapabilityState.AVAILABLE, CapabilityState.UNAVAILABLE)

    assert caps["web_search"].available is True
    assert caps["web_search"].state == CapabilityState.AVAILABLE

    assert caps["browser"].available is True
    assert caps["browser"].state == CapabilityState.AVAILABLE


def test_capability_registry_dynamic_update():
    """Capabilities can be updated dynamically at runtime."""
    reg = CapabilityRegistry()
    reg.set_availability("display", available=False, state=CapabilityState.UNAVAILABLE, reason="Hardware failed")
    caps = reg.get_capabilities()
    assert caps["display"].available is False
    assert caps["display"].state == CapabilityState.UNAVAILABLE
    assert caps["display"].reason == "Hardware failed"


# ==========================================
# 4. Error Hierarchy & Exception Handling
# ==========================================


def test_system_tool_error_to_dict():
    """SystemToolError serializes to expected structured error dictionary."""
    err = SystemOperationFailedError("Operation failed on Windows", tool_name="system.open_app")
    err_dict = err.to_dict()

    assert err_dict["error_code"] == "OPERATION_FAILED"
    assert err_dict["message"] == "Operation failed on Windows"
    assert err_dict["tool_name"] == "system.open_app"
    assert err_dict["retryable"] is False
    assert err_dict["user_action_required"] is False


def test_unimplemented_operations_raise_structured_error():
    """Calling unimplemented future operations on base adapter raises NotImplementedSystemError."""
    from mj.tools.system.adapters.base import BaseSystemAdapter

    class MinimalAdapter(BaseSystemAdapter):
        def get_platform(self) -> str:
            return "minimal"
        def is_available(self) -> bool:
            return True
        def check_dependencies(self):
            return {}

    adapter = MinimalAdapter()

    with pytest.raises(NotImplementedSystemError) as exc_win:
        asyncio.run(adapter.window_operations("focus", "Notepad"))
    assert exc_win.value.error_code == SystemToolErrorCode.NOT_IMPLEMENTED
    assert "window_operations" in str(exc_win.value)


# ==========================================
# 5. BaseSystemTool Execution & Timeout Contract
# ==========================================


@pytest.mark.asyncio
async def test_base_system_tool_successful_execution():
    """BaseSystemTool executes and returns structured SystemToolResult dictionary."""
    fake_adapter = FakeSystemAdapter()
    tool = ConcreteTestSystemTool(adapter=fake_adapter)
    ctx = ExecutionContext(task_id="t1")

    res = await tool.execute(ctx, {"param": "valid"})
    assert res["success"] is True
    assert res["status"] == "COMPLETED"
    assert res["data"]["platform"] == "windows"


@pytest.mark.asyncio
async def test_base_system_tool_timeout_enforcement():
    """BaseSystemTool enforces execution timeout budget and raises SystemOperationTimeoutError."""
    fake_adapter = FakeSystemAdapter()
    tool = ConcreteTestSystemTool(adapter=fake_adapter)
    ctx = ExecutionContext(task_id="t_timeout")

    with pytest.raises(SystemOperationTimeoutError) as exc_info:
        await tool.execute(ctx, {"param": "raise_timeout"})

    assert exc_info.value.error_code == SystemToolErrorCode.OPERATION_TIMEOUT
    assert exc_info.value.retryable is True


@pytest.mark.asyncio
async def test_base_system_tool_error_propagation():
    """Structured system tool errors propagate cleanly through the tool boundary."""
    fake_adapter = FakeSystemAdapter()
    tool = ConcreteTestSystemTool(adapter=fake_adapter)
    ctx = ExecutionContext(task_id="t_err")

    with pytest.raises(SystemOperationFailedError) as exc_info:
        await tool.execute(ctx, {"param": "raise_error"})

    assert exc_info.value.error_code == SystemToolErrorCode.OPERATION_FAILED
    assert "Forced operation failure" in str(exc_info.value)


# ==========================================
# 6. Verification Contract
# ==========================================


@pytest.mark.asyncio
async def test_base_system_verifier_contract():
    """BaseSystemVerifier returns verified status for baseline operations."""
    verifier = BaseSystemVerifier()
    from mj.domain.enums import VerificationStatus
    from mj.domain.task import TaskStep

    step = TaskStep(step_id="s1", task_id="t1", sequence=0, description="Verification test")
    ctx = ExecutionContext(task_id="t1")

    v_res = await verifier.verify(step, ctx)
    assert v_res.status == VerificationStatus.NOT_REQUIRED
    assert v_res.verified is True
