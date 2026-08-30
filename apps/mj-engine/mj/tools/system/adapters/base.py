"""Abstract platform-neutral SystemAdapter base contract."""

from abc import ABC, abstractmethod
from typing import Any

from mj.tools.system.capabilities import CapabilityRegistry
from mj.tools.system.errors import NotImplementedSystemError
from mj.tools.system.models import (
    SystemCapability,
    SystemDependency,
    SystemStatus,
    SystemStatusState,
    SystemToolResult,
)


class BaseSystemAdapter(ABC):
    """Abstract platform adapter separating operating system APIs from the MJ reasoning engine."""

    def __init__(self, capability_registry: CapabilityRegistry | None = None) -> None:
        self.capability_registry = capability_registry or CapabilityRegistry()

    @abstractmethod
    def get_platform(self) -> str:
        """Return operating system platform string (e.g. 'windows', 'linux', 'macos')."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this adapter is running on a compatible host OS and ready."""

    @abstractmethod
    def check_dependencies(self) -> dict[str, SystemDependency]:
        """Perform dynamic runtime dependency probe and return status per package."""

    def get_capabilities(self) -> dict[str, SystemCapability]:
        """Return discovered capabilities from registry."""
        return self.capability_registry.get_capabilities()

    def get_status(self) -> SystemStatus:
        """Generate structured system status report."""
        deps = self.check_dependencies()
        dep_quick_map = {name: d.status.value for name, d in deps.items()}
        is_supported = self.is_available()

        all_deps_available = all(d.available for d in deps.values()) if deps else True

        if not is_supported:
            state = SystemStatusState.UNAVAILABLE
        elif not all_deps_available:
            state = SystemStatusState.DEGRADED
        else:
            state = SystemStatusState.READY

        return SystemStatus(
            platform=self.get_platform(),
            adapter=self.__class__.__name__,
            status=state,
            available=is_supported and state != SystemStatusState.UNAVAILABLE,
            dependencies=dep_quick_map,
            dependency_details=deps,
            capabilities=self.get_capabilities(),
        )

    # ==========================================
    # Future Operation Contracts (Phase 2.2 - 2.11)
    # ==========================================

    async def launch_application(
        self, application_name: str, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Launch an application on the host desktop."""
        raise NotImplementedSystemError("launch_application", phase_target="Phase 2.3")

    async def open_location(self, target_path: str, arguments: dict[str, Any] | None = None) -> SystemToolResult:
        """Open File Explorer at specified directory, drive, or virtual location."""
        raise NotImplementedSystemError("open_location", phase_target="Phase 2.4")

    async def close_application(self, target: str | int, force: bool = False) -> SystemToolResult:
        """Close an application by name, window title, or PID."""
        raise NotImplementedSystemError("close_application", phase_target="Phase 2.3")

    async def create_folder(self, path: str, name: str) -> SystemToolResult:
        """Create a directory on the local filesystem."""
        raise NotImplementedSystemError("create_folder", phase_target="Phase 2.5")

    async def search_files(
        self, query: str, root_path: str | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Search local filesystem for files or directories matching query."""
        raise NotImplementedSystemError("search_files", phase_target="Phase 2.6")

    async def set_volume(self, level: int) -> SystemToolResult:
        """Set master audio output volume percentage [0 - 100]."""
        raise NotImplementedSystemError("set_volume", phase_target="Phase 2.7")

    async def get_volume(self) -> SystemToolResult:
        """Retrieve current master audio output volume percentage."""
        raise NotImplementedSystemError("get_volume", phase_target="Phase 2.7")

    async def volume_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Control Windows master volume: get, set, increase, decrease, mute, or unmute."""
        raise NotImplementedSystemError("volume_control", phase_target="Phase 2.7")

    async def set_brightness(self, level: int) -> SystemToolResult:
        """Set screen display brightness percentage [0 - 100]."""
        raise NotImplementedSystemError("set_brightness", phase_target="Phase 2.8")

    async def get_brightness(self) -> SystemToolResult:
        """Retrieve current screen display brightness percentage."""
        raise NotImplementedSystemError("get_brightness", phase_target="Phase 2.8")

    async def brightness_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Control Windows display brightness: get, set, increase, or decrease."""
        raise NotImplementedSystemError("brightness_control", phase_target="Phase 2.8")

    async def list_processes(self, filter_name: str | None = None) -> SystemToolResult:
        """List active processes and resource metrics."""
        raise NotImplementedSystemError("list_processes", phase_target="Phase 2.9")

    async def process_monitor(
        self,
        action: str = "list",
        query: str | None = None,
        sort_by: str = "cpu",
        limit: int = 20,
        pid: int | None = None,
    ) -> SystemToolResult:
        """Inspect, search, rank, and count running processes."""
        raise NotImplementedSystemError("process_monitor", phase_target="Phase 2.9")

    async def system_overview(
        self,
        action: str = "overview",
        top_process_limit: int = 10,
        include_processes: bool = True,
        include_disk: bool = False,
    ) -> SystemToolResult:
        """Retrieve overall system health, CPU, RAM, process ranking, and Task Manager metrics."""
        raise NotImplementedSystemError("system_overview", phase_target="Phase 2.10")

    async def get_system_info(self) -> SystemToolResult:
        """Retrieve host hardware, OS build, CPU, and memory metrics."""
        raise NotImplementedSystemError("get_system_info", phase_target="Phase 2.9")

    async def window_operations(self, action: str, window_target: str | int) -> SystemToolResult:
        """Perform window focus, minimize, maximize, or restore operations."""
        raise NotImplementedSystemError("window_operations", phase_target="Phase 2.11")

    async def window_control(
        self,
        action: str = "list",
        target: str | int | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        """Control Windows desktop windows: list, active, find, focus, minimize, maximize, restore, close, move, resize, snap."""
        raise NotImplementedSystemError("window_control", phase_target="Phase 2.11")

    async def file_operations(
        self,
        operation: str,
        source: str,
        destination: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        """Perform controlled local filesystem operations: rename, copy, move, and delete."""
        raise NotImplementedSystemError("file_operations", phase_target="Phase 2.12")



