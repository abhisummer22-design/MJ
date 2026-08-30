"""Deterministic fake system adapter for unit and integration testing."""

from typing import Any

from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.capabilities import CapabilityRegistry
from mj.tools.system.errors import (
    SystemOperationFailedError,
    SystemOperationTimeoutError,
    SystemPermissionDeniedError,
    UnsupportedPlatformError,
)
from mj.tools.system.models import (
    DependencyStatus,
    SystemDependency,
    SystemToolResult,
)


class FakeSystemAdapter(BaseSystemAdapter):
    """Configurable mock adapter for deterministic unit tests without real OS side-effects."""

    def __init__(
        self,
        platform_name: str = "windows",
        is_available_flag: bool = True,
        dependencies: dict[str, SystemDependency] | None = None,
        capability_registry: CapabilityRegistry | None = None,
    ) -> None:
        super().__init__(capability_registry=capability_registry)
        self.platform_name = platform_name
        self.is_available_flag = is_available_flag
        self.dependencies = dependencies or {
            "psutil": SystemDependency(name="psutil", available=True, status=DependencyStatus.AVAILABLE),
            "pyautogui": SystemDependency(name="pyautogui", available=True, status=DependencyStatus.AVAILABLE),
            "pywin32": SystemDependency(name="pywin32", available=True, status=DependencyStatus.AVAILABLE),
        }
        self.should_timeout: bool = False
        self.should_fail_permission: bool = False
        self.should_fail_general: bool = False
        self.custom_result_data: dict[str, Any] = {}

    def get_platform(self) -> str:
        return self.platform_name

    def is_available(self) -> bool:
        return self.is_available_flag

    def check_dependencies(self) -> dict[str, SystemDependency]:
        return dict(self.dependencies)

    async def _handle_mock_execution(self, operation_name: str, payload: dict[str, Any]) -> SystemToolResult:
        if not self.is_available():
            raise UnsupportedPlatformError(platform_name=self.platform_name, tool_name=operation_name)
        if self.should_fail_permission:
            raise SystemPermissionDeniedError(
                f"Permission denied for mock operation '{operation_name}'", tool_name=operation_name
            )
        if self.should_timeout:
            raise SystemOperationTimeoutError(f"Mock operation '{operation_name}' timed out", tool_name=operation_name)
        if self.should_fail_general:
            raise SystemOperationFailedError(
                f"Mock operation '{operation_name}' failed intentionally", tool_name=operation_name
            )

        data = {**payload, **self.custom_result_data}
        return SystemToolResult(
            success=True,
            status="COMPLETED",
            data=data,
            verification_status="NOT_REQUIRED",
        )

    async def launch_application(
        self, application_name: str, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        return await self._handle_mock_execution("launch_application", {"application": application_name, "pid": 9999})

    async def open_location(self, target_path: str, arguments: dict[str, Any] | None = None) -> SystemToolResult:
        return await self._handle_mock_execution(
            "open_location", {"target_path": target_path, "pid": 8888, "started": True}
        )

    async def close_application(self, target: str | int, force: bool = False) -> SystemToolResult:
        return await self._handle_mock_execution("close_application", {"closed": True, "target": target})

    async def create_folder(self, path: str, name: str) -> SystemToolResult:
        return await self._handle_mock_execution("create_folder", {"created": True, "path": f"{path}/{name}"})

    async def search_files(
        self, query: str, root_path: str | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        mock_results = [
            {
                "result_id": "item_1",
                "name": f"{query}.pdf" if "." not in query else query,
                "path": f"{root_path or 'C:/Users/Test/Downloads'}/{query}.pdf"
                if "." not in query
                else f"{root_path or 'C:/Users/Test/Downloads'}/{query}",
                "type": "file",
                "extension": ".pdf",
                "size": 1024,
                "modified_at": "2026-08-29T00:00:00+00:00",
                "created_at": "2026-08-29T00:00:00+00:00",
                "source": "fake_filesystem",
                "confidence": 1.0,
                "verified": True,
            }
        ]
        return await self._handle_mock_execution(
            "search_files",
            {
                "query": query,
                "scope": root_path or "Downloads",
                "resolved_scope_path": root_path or "C:/Users/Test/Downloads",
                "file_type": (arguments or {}).get("file_type", "both"),
                "extension": (arguments or {}).get("extension"),
                "total_matches": len(mock_results),
                "returned_matches": len(mock_results),
                "truncated": False,
                "results": mock_results,
                "duration_ms": 1.5,
            },
        )

    async def get_volume(self) -> SystemToolResult:
        return await self._handle_mock_execution("get_volume", {"volume": 50, "muted": False})

    async def set_volume(self, level: int) -> SystemToolResult:
        return await self._handle_mock_execution("set_volume", {"volume": level, "muted": False, "updated": True})

    async def volume_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        vol = int(value) if value is not None else 50
        return await self._handle_mock_execution(
            "volume_control",
            {
                "action": action,
                "volume": vol,
                "muted": action == "mute",
                "status": "COMPLETED",
                "verified": True,
            },
        )

    async def get_brightness(self) -> SystemToolResult:
        return await self._handle_mock_execution("get_brightness", {"brightness": 60, "supported": True})

    async def set_brightness(self, level: int) -> SystemToolResult:
        return await self._handle_mock_execution("set_brightness", {"brightness": level, "supported": True, "updated": True})

    async def brightness_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        bright = int(value) if value is not None else 60
        return await self._handle_mock_execution(
            "brightness_control",
            {
                "action": action,
                "brightness": bright,
                "supported": True,
                "status": "COMPLETED",
                "verified": True,
            },
        )

    async def list_processes(self, filter_name: str | None = None) -> SystemToolResult:
        return await self.process_monitor(action="list", query=filter_name)

    async def process_monitor(
        self,
        action: str = "list",
        query: str | None = None,
        sort_by: str = "cpu",
        limit: int = 20,
        pid: int | None = None,
    ) -> SystemToolResult:
        mock_processes = [
            {"pid": 1001, "name": "chrome.exe", "cpu_percent": 12.5, "memory_bytes": 524288000, "memory_percent": 3.2, "verified": True},
            {"pid": 2001, "name": "code.exe", "cpu_percent": 24.1, "memory_bytes": 1073741824, "memory_percent": 6.5, "verified": True},
        ]
        return await self._handle_mock_execution(
            "process_monitor",
            {
                "action": action,
                "query": query,
                "sort_by": sort_by,
                "limit": limit,
                "total_processes": 150,
                "returned_count": len(mock_processes),
                "results": mock_processes,
                "status": "COMPLETED",
                "verified": True,
            },
        )

    async def system_overview(
        self,
        action: str = "overview",
        top_process_limit: int = 10,
        include_processes: bool = True,
        include_disk: bool = False,
    ) -> SystemToolResult:
        return await self._handle_mock_execution(
            "system_overview",
            {
                "action": action,
                "cpu_percent": 22.4,
                "cpu_cores_logical": 8,
                "cpu_cores_physical": 4,
                "memory_percent": 48.5,
                "memory_total_bytes": 34359738368,
                "memory_used_bytes": 16664473108,
                "memory_available_bytes": 17695265260,
                "process_count": 150,
                "uptime_seconds": 120450.0,
                "uptime_formatted": "1d 9h 27m",
                "health_status": "HEALTHY",
                "health_reasons": ["CPU nominal", "RAM nominal"],
                "status": "COMPLETED",
                "verified": True,
            },
        )

    async def get_system_info(self) -> SystemToolResult:
        return await self._handle_mock_execution("get_system_info", {"platform": self.platform_name, "cpu_count": 8})

    async def window_operations(
        self,
        action: str = "focus",
        window_target: str | int | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        return await self.window_control(action=action, target=window_target, arguments=arguments)

    async def window_control(
        self,
        action: str = "list",
        target: str | int | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        mock_win = {
            "window_id": "win_1001",
            "handle": 1001,
            "hwnd": 1001,
            "title": "Untitled - Notepad",
            "process_id": 2001,
            "process_name": "notepad.exe",
            "application_name": "Notepad",
            "state": "normal",
            "is_active": True,
            "is_foreground": True,
            "visible": True,
            "is_visible": True,
            "is_minimized": False,
            "is_maximized": False,
            "enabled": True,
            "rect": {"left": 100, "top": 100, "right": 900, "bottom": 700, "width": 800, "height": 600},
            "x": 100,
            "y": 100,
            "width": 800,
            "height": 600,
        }
        return await self._handle_mock_execution(
            "window_control",
            {
                "action": action,
                "target": target,
                "window": mock_win if action != "list" else None,
                "previous_state": "normal" if action != "list" else None,
                "current_state": "normal" if action != "list" else "LISTED",
                "matched_windows": [mock_win],
                "status": "COMPLETED",
                "verified": True,
                "message": f"Successfully performed '{action}' in mock adapter.",
            },
        )

    async def file_operations(
        self,
        operation: str,
        source: str,
        destination: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        return await self._handle_mock_execution(
            "file_operations",
            {
                "operation": operation,
                "source": source,
                "destination": destination,
                "source_exists_before": True,
                "source_exists_after": operation == "copy",
                "destination_exists_after": True if destination else None,
                "is_directory": False,
                "size_bytes": 1024,
                "status": "COMPLETED",
                "verified": True,
                "message": f"Successfully executed '{operation}' on mock filesystem.",
                "evidence": f"Mock file operation '{operation}' verified",
            },
        )


