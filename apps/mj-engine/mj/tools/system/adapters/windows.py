"""Windows platform adapter implementation for MJ Personal AI Assistant."""

import importlib
import sys
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.capabilities import CapabilityRegistry
from mj.tools.system.errors import UnsupportedPlatformError
from mj.tools.system.models import (
    DependencyStatus,
    PlatformType,
    SystemDependency,
    SystemToolResult,
)

logger = get_logger("mj.tools.system.adapters.windows")


class WindowsAdapter(BaseSystemAdapter):
    """Encapsulates Windows-specific APIs, dynamic package probes, and capability isolation."""

    def __init__(self, capability_registry: CapabilityRegistry | None = None) -> None:
        super().__init__(capability_registry=capability_registry)
        self._cached_dependencies: dict[str, SystemDependency] | None = None

    def get_platform(self) -> str:
        """Return platform name."""
        return PlatformType.WINDOWS.value

    def is_available(self) -> bool:
        """Return True if host operating system is Windows (win32)."""
        return sys.platform == "win32"

    def _probe_package(self, package_name: str, import_target: str | None = None) -> SystemDependency:
        """Dynamically check if an external package is installed and importable."""
        target = import_target or package_name
        try:
            mod = importlib.import_module(target)
            version = getattr(mod, "__version__", None)
            return SystemDependency(
                name=package_name,
                available=True,
                version=str(version) if version else "available",
                status=DependencyStatus.AVAILABLE,
                error=None,
            )
        except Exception as err:  # noqa: BLE001
            return SystemDependency(
                name=package_name,
                available=False,
                version=None,
                status=DependencyStatus.MISSING,
                error=str(err),
            )

    def check_dependencies(self, force_refresh: bool = False) -> dict[str, SystemDependency]:
        """Perform dynamic runtime dependency probe for Windows system packages."""
        if self._cached_dependencies is not None and not force_refresh:
            return self._cached_dependencies

        deps = {
            "psutil": self._probe_package("psutil"),
            "pyautogui": self._probe_package("pyautogui"),
            "pywin32": self._probe_package("pywin32", import_target="win32api"),
        }
        self._cached_dependencies = deps
        return deps

    def _ensure_platform_supported(self) -> None:
        """Raise UnsupportedPlatformError if running on a non-Windows OS."""
        if not self.is_available():
            raise UnsupportedPlatformError(platform_name=sys.platform)

    async def launch_application(
        self, application_name: str, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Launch an application on Windows desktop using direct executable spawn."""
        self._ensure_platform_supported()

        exe_path = application_name
        if arguments and "executable_path" in arguments:
            exe_path = str(arguments["executable_path"])

        try:
            import subprocess

            from mj.tools.system.models import SystemToolResult

            creation_flags = 0
            if sys.platform == "win32":
                creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
                )

            proc = subprocess.Popen(  # noqa: ASYNC220
                [exe_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                close_fds=True,
            )
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data={
                    "application": application_name,
                    "executable_path": exe_path,
                    "pid": proc.pid,
                    "started": True,
                },
                verification_status="NOT_REQUIRED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute Windows process '{exe_path}': {err}",
                tool_name="system.open_application",
            ) from err

    async def open_location(self, target_path: str, arguments: dict[str, Any] | None = None) -> SystemToolResult:
        """Open File Explorer at specified directory, drive, or virtual location on Windows."""
        self._ensure_platform_supported()

        try:
            import subprocess

            from mj.tools.system.models import SystemToolResult

            creation_flags = 0
            if sys.platform == "win32":
                creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
                )

            args = ["explorer.exe"]
            if target_path and str(target_path).strip():
                args.append(str(target_path).strip())

            proc = subprocess.Popen(  # noqa: ASYNC220
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                close_fds=True,
            )
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data={
                    "target_path": target_path,
                    "pid": proc.pid,
                    "started": True,
                },
                verification_status="NOT_REQUIRED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to open location '{target_path}' on Windows: {err}",
                tool_name="system.open_system_location",
            ) from err

    async def search_files(
        self, query: str, root_path: str | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Search local filesystem for files and folders matching query."""
        self._ensure_platform_supported()

        from mj.tools.system.search.service import FileSearchService

        service = FileSearchService()
        args = arguments or {}
        scope = root_path or args.get("scope") or "Downloads"
        file_type = args.get("file_type", "both")
        extension = args.get("extension")
        limit = args.get("limit", 20)

        try:
            payload = await service.search(
                query=query,
                scope=scope,
                file_type=file_type,
                extension=extension,
                limit=limit,
            )
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data=payload.model_dump(),
                verification_status="VERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute Windows file search for '{query}': {err}",
                tool_name="system.search_files",
            ) from err

    async def get_volume(self) -> SystemToolResult:
        """Retrieve current master audio output volume percentage."""
        return await self.volume_control("get")

    async def set_volume(self, level: int) -> SystemToolResult:
        """Set master audio output volume percentage [0 - 100]."""
        return await self.volume_control("set", value=level)

    async def volume_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Control Windows master volume: get, set, increase, decrease, mute, or unmute."""
        self._ensure_platform_supported()

        from mj.tools.system.audio.service import AudioVolumeService

        service = AudioVolumeService()
        args = arguments or {}
        val = value if value is not None else args.get("value")

        try:
            res = await service.execute_action(action=action, value=val)
            return SystemToolResult(
                success=True,
                status="COMPLETED",
                data=res.model_dump(),
                verification_status="VERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute volume action '{action}': {err}",
                tool_name="system.volume_control",
            ) from err

    async def get_brightness(self) -> SystemToolResult:
        """Retrieve current screen display brightness percentage."""
        return await self.brightness_control("get")

    async def set_brightness(self, level: int) -> SystemToolResult:
        """Set screen display brightness percentage [0 - 100]."""
        return await self.brightness_control("set", value=level)

    async def brightness_control(
        self, action: str, value: float | None = None, arguments: dict[str, Any] | None = None
    ) -> SystemToolResult:
        """Control Windows display brightness: get, set, increase, or decrease."""
        self._ensure_platform_supported()

        from mj.tools.system.display.service import DisplayBrightnessService

        service = DisplayBrightnessService()
        args = arguments or {}
        val = value if value is not None else args.get("value")

        try:
            res = await service.execute_action(action=action, value=val)
            return SystemToolResult(
                success=res.supported and res.status == "COMPLETED",
                status=res.status,
                data=res.model_dump(),
                verification_status="VERIFIED" if res.verified else "UNVERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute brightness action '{action}': {err}",
                tool_name="system.brightness_control",
            ) from err

    async def list_processes(self, filter_name: str | None = None) -> SystemToolResult:
        """List active processes and resource metrics."""
        return await self.process_monitor(action="list", query=filter_name)

    async def process_monitor(
        self,
        action: str = "list",
        query: str | None = None,
        sort_by: str = "cpu",
        limit: int = 20,
        pid: int | None = None,
    ) -> SystemToolResult:
        """Inspect, search, rank, and count running Windows processes."""
        self._ensure_platform_supported()

        from mj.tools.system.processes.service import ProcessMonitorService

        service = ProcessMonitorService()

        try:
            res = await service.execute_action(
                action=action,
                query=query,
                sort_by=sort_by,
                limit=limit,
                pid=pid,
            )
            return SystemToolResult(
                success=res.status == "COMPLETED",
                status=res.status,
                data=res.model_dump(),
                verification_status="VERIFIED" if res.verified else "UNVERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute process monitoring action '{action}': {err}",
                tool_name="system.process_monitor",
            ) from err

    async def system_overview(
        self,
        action: str = "overview",
        top_process_limit: int = 10,
        include_processes: bool = True,
        include_disk: bool = False,
    ) -> SystemToolResult:
        """Retrieve overall system health, CPU, RAM, process ranking, and Task Manager metrics."""
        self._ensure_platform_supported()

        from mj.tools.system.overview.service import SystemOverviewService

        service = SystemOverviewService()

        try:
            res = await service.execute_action(
                action=action,
                top_process_limit=top_process_limit,
                include_processes=include_processes,
                include_disk=include_disk,
            )
            return SystemToolResult(
                success=res.status == "COMPLETED",
                status=res.status,
                data=res.model_dump(),
                verification_status="VERIFIED" if res.verified else "UNVERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute system overview action '{action}': {err}",
                tool_name="system.system_overview",
            ) from err

    async def window_operations(
        self,
        action: str = "focus",
        window_target: str | int | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        """Perform window focus, minimize, maximize, restore, move, resize, snap, list, or close."""
        return await self.window_control(action=action, target=window_target, arguments=arguments)

    async def window_control(
        self,
        action: str = "list",
        target: str | int | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        """Controlled Windows window management: list, active, find, focus, minimize, maximize, restore, close, move, resize, snap."""
        self._ensure_platform_supported()

        from mj.tools.system.windows.service import WindowsWindowService

        service = WindowsWindowService()
        args = arguments or {}
        win_target = target if target is not None else (args.get("target") or args.get("title"))

        try:
            res = await service.execute_action(
                action=action,
                target=win_target,
                title=args.get("title"),
                hwnd=args.get("hwnd"),
                handle=args.get("handle"),
                process_name=args.get("process_name"),
                application_name=args.get("application_name"),
                visible_only=args.get("visible_only", True),
                x=args.get("x"),
                y=args.get("y"),
                width=args.get("width"),
                height=args.get("height"),
                snap_direction=args.get("snap_direction"),
                force=args.get("force", False),
            )
            return SystemToolResult(
                success=res.status == "COMPLETED",
                status=res.status,
                data=res.model_dump(),
                verification_status="VERIFIED" if res.verified else "UNVERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute window control action '{action}': {err}",
                tool_name="system.window_control",
            ) from err

    async def file_operations(
        self,
        operation: str,
        source: str,
        destination: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> SystemToolResult:
        """Perform controlled local filesystem operations: rename, copy, move, and delete."""
        self._ensure_platform_supported()

        from mj.tools.system.files.service import FileOperationService

        service = FileOperationService()
        args = arguments or {}
        overwrite_auth = args.get("overwrite_authorized", False)
        force = args.get("force", False)
        dry_run = args.get("dry_run", False)

        try:
            res = await service.execute_action(
                operation=operation,
                source=source,
                destination=destination or args.get("destination"),
                overwrite_authorized=overwrite_auth,
                force=force,
                dry_run=dry_run,
            )

            return SystemToolResult(
                success=res.status == "COMPLETED" or res.status == "DRY_RUN",
                status=res.status,
                data=res.model_dump(),
                verification_status="VERIFIED" if res.verified else "UNVERIFIED",
            )
        except Exception as err:
            from mj.tools.system.errors import SystemOperationFailedError

            raise SystemOperationFailedError(
                f"Failed to execute file operation '{operation}': {err}",
                tool_name="system.file_operations",
            ) from err



