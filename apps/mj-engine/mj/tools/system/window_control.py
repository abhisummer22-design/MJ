"""Controlled WindowControlTool and related window tools for Phase 2.11 Windows Window Control."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import (
    PermissionDeniedExecutionError,
    ToolArgumentInvalidError,
    ToolExecutionFailedError,
)
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.windows.errors import (
    AmbiguousWindowTargetError,
    InvalidWindowCoordinatesError,
    WindowAccessDeniedError,
    WindowError,
    WindowNotFoundError,
    WindowOperationFailedError,
    WindowOperationTimeoutError,
    WindowStateVerificationFailedError,
    WindowVerificationFailedError,
)
from mj.tools.system.windows.models import (
    SnapDirection,
    WindowAction,
    WindowControlArgs,
    WindowOperationsArgs,
)
from mj.tools.system.windows.service import WindowsWindowService


class WindowControlTool(BaseTool):
    """Safely inspects, lists, finds, focuses, minimizes, maximizes, restores, moves, resizes, snaps, or closes Windows desktop windows."""

    name = "system.window_control"
    description = "Controlled Windows window management: list, active, find, focus, minimize, maximize, restore, close, move, resize, or snap desktop windows"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = WindowControlArgs
    default_timeout_seconds = 6.0

    def __init__(self, service: WindowsWindowService | None = None) -> None:
        self.service = service or WindowsWindowService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate window operation arguments, execute via Windows service, and return structured result."""
        # Validate arguments through Pydantic schema
        try:
            validated_args = self.args_schema.model_validate(arguments or {})
        except Exception as err:
            raise ToolArgumentInvalidError(self.name, f"Invalid arguments: {err}") from err

        action = validated_args.action
        target = validated_args.target
        title = validated_args.title
        hwnd = validated_args.hwnd
        handle = validated_args.handle
        process_name = validated_args.process_name
        application_name = validated_args.application_name
        visible_only = validated_args.visible_only
        x = validated_args.x
        y = validated_args.y
        width = validated_args.width
        height = validated_args.height
        snap_direction = validated_args.snap_direction
        force = bool(validated_args.force)

        try:
            result = await self.service.execute_action(
                action=action,
                target=target,
                title=title,
                hwnd=hwnd,
                handle=handle,
                process_name=process_name,
                application_name=application_name,
                visible_only=visible_only,
                x=x,
                y=y,
                width=width,
                height=height,
                snap_direction=snap_direction,
                force=force,
                timeout_seconds=self.default_timeout_seconds,
                dry_run=dry_run,
            )
            return result.model_dump()

        except (AmbiguousWindowTargetError, InvalidWindowCoordinatesError, WindowNotFoundError) as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except WindowAccessDeniedError as err:
            raise PermissionDeniedExecutionError(self.name, err.message) from err
        except (
            WindowOperationFailedError,
            WindowOperationTimeoutError,
            WindowStateVerificationFailedError,
            WindowVerificationFailedError,
            WindowError,
        ) as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error managing window: {err}") from err


class ListWindowsTool(WindowControlTool):
    """Convenience tool for enumerating active visible desktop windows."""

    name = "system.list_windows"
    description = "List all active, visible top-level desktop windows"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.LIST.value
        return await super().execute(context, args, dry_run=dry_run)


class ActiveWindowTool(WindowControlTool):
    """Convenience tool for querying the currently active foreground window."""

    name = "system.active_window"
    description = "Get metadata of the currently active foreground desktop window"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.ACTIVE.value
        return await super().execute(context, args, dry_run=dry_run)


class FindWindowTool(WindowControlTool):
    """Convenience tool for finding windows by title, process, or application name."""

    name = "system.find_window"
    description = (
        "Find a specific OPEN, VISIBLE desktop window by title, executable, or application name. "
        "Use only for questions about a window's on-screen state (is it open, minimized, its position). "
        "Do NOT use for CPU/RAM usage, process status, or 'is X running in the background' - use "
        "system.process_monitor for that instead."
    )
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.FIND.value
        return await super().execute(context, args, dry_run=dry_run)


class FocusWindowTool(WindowControlTool):
    """Convenience tool for activating / focusing a window."""

    name = "system.focus_window"
    description = "Bring a specific window to the foreground and activate keyboard input"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.FOCUS.value
        return await super().execute(context, args, dry_run=dry_run)


class MinimizeWindowTool(WindowControlTool):
    """Convenience tool for minimizing a window."""

    name = "system.minimize_window"
    description = "Minimize a specific window or application to the taskbar"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.MINIMIZE.value
        return await super().execute(context, args, dry_run=dry_run)


class MaximizeWindowTool(WindowControlTool):
    """Convenience tool for maximizing a window."""

    name = "system.maximize_window"
    description = "Maximize a specific window to fill the entire desktop screen"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.MAXIMIZE.value
        return await super().execute(context, args, dry_run=dry_run)


class RestoreWindowTool(WindowControlTool):
    """Convenience tool for restoring a window."""

    name = "system.restore_window"
    description = "Restore a window from minimized or maximized state to its standard geometry"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.RESTORE.value
        return await super().execute(context, args, dry_run=dry_run)


class CloseWindowTool(WindowControlTool):
    """Convenience tool for closing a window."""

    name = "system.close_window"
    description = "Gracefully close a specific application window"
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.IRREVERSIBLE_SIDE_EFFECT

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.CLOSE.value
        return await super().execute(context, args, dry_run=dry_run)


class SnapWindowTool(WindowControlTool):
    """Convenience tool for snapping / tiling a window to screen zones."""

    name = "system.snap_window"
    description = "Snap a window to the left, right, top, bottom, or corner quadrant of the monitor"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        args["action"] = WindowAction.SNAP.value
        return await super().execute(context, args, dry_run=dry_run)


class WindowOperationsTool(WindowControlTool):
    """Backward-compatible alias tool for system.window_operations."""

    name = "system.window_operations"
    description = "Manage Windows desktop windows: focus/activate, minimize, maximize, restore, move, resize, snap/tile, list, or close"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = WindowOperationsArgs
