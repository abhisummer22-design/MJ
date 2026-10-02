"""Service layer orchestrating Windows window operations, discovery, safety checks, and verification (Phase 2.11)."""

import asyncio
from typing import Any

from mj.core.config import get_settings
from mj.core.logging import get_logger
from mj.tools.system.windows.errors import (
    AmbiguousWindowTargetError,
    InvalidWindowCoordinatesError,
    WindowAccessDeniedError,
    WindowError,
    WindowNotFoundError,
    WindowOperationFailedError,
    WindowOperationTimeoutError,
)
from mj.tools.system.windows.models import (
    SnapDirection,
    WindowAction,
    WindowControlResultData,
    WindowInfo,
    WindowOperationsResultData,
    WindowRect,
    WindowState,
)
from mj.tools.system.windows.provider import BaseWindowProvider, WindowsWindowProvider
from mj.tools.system.windows.verifier import WindowsWindowVerifier

logger = get_logger("mj.tools.system.windows.service")


_READ_ONLY_ACTIONS = frozenset({"list"})
"""Window actions that observe rather than act. These stay available while APP_ENV=test."""


class WindowsWindowService:
    """Coordinates window discovery, validation, native execution, and state verification."""

    def __init__(
        self,
        provider: BaseWindowProvider | None = None,
        verifier: WindowsWindowVerifier | None = None,
    ) -> None:
        self.provider = provider or WindowsWindowProvider()
        # True only when nothing was injected, i.e. this is bound to the real desktop. Tests inject a
        # fake provider, and a service holding a fake cannot move a real window - so there is nothing
        # to protect, and keying the guard on this rather than on APP_ENV alone means it does not have
        # to be switched off for them.
        self._reaches_the_real_desktop = provider is None
        self.verifier = verifier or WindowsWindowVerifier(self.provider)

    async def list_windows(self, visible_only: bool = True) -> list[WindowInfo]:
        """Asynchronously retrieve list of active top-level desktop windows."""
        return await asyncio.to_thread(self.provider.list_windows, visible_only=visible_only)

    async def get_active_window(self) -> WindowInfo | None:
        """Asynchronously retrieve the active foreground desktop window."""
        return await asyncio.to_thread(self.provider.get_active_window)

    async def find_window(
        self,
        target: str | int | None = None,
        title: str | None = None,
        hwnd: int | None = None,
        process_name: str | None = None,
        application_name: str | None = None,
    ) -> tuple[WindowInfo, list[WindowInfo]]:
        """Asynchronously find target window matching query criteria."""
        return await asyncio.to_thread(
            self.provider.find_window,
            target=target,
            title=title,
            hwnd=hwnd,
            process_name=process_name,
            application_name=application_name,
        )

    async def _ensure_a_real_desktop_is_allowed(self, action: str | None = None) -> None:
        """The guard, narrowed to the two cases it exists for.

        Only a service bound to the real desktop needs protecting, and only an action that moves
        something needs protecting it from. `list` only reads the window list, so it is left alone -
        blocking it would refuse a harmless request and break the API's own read endpoints for no
        reason.
        """
        if self._reaches_the_real_desktop and str(action or "").lower() not in _READ_ONLY_ACTIONS:
            await self._ensure_not_blocking_the_real_desktop()

    @staticmethod
    async def _ensure_not_blocking_the_real_desktop() -> None:
        """Refuse to move, resize, close or focus a real window while the tests are running.

        The power and radio backends refuse outright under APP_ENV=test, because a test that reaches
        them by mistake would shut down or disconnect the machine running the suite. This is the same
        hazard: window control moves, closes and reorders whatever is on the developer's actual
        desktop. It was unguarded, and running the suite was enough to close and reopen windows
        unbidden. Reading is unaffected - list_windows, get_active_window and find_window only look,
        and tests legitimately need them.
        """
        if get_settings().APP_ENV == "test":
            raise WindowOperationFailedError("Window control is switched off in the test environment.")

    async def execute_action(
        self,
        action: str | WindowAction = WindowAction.FOCUS,
        target: str | int | None = None,
        title: str | None = None,
        hwnd: int | None = None,
        handle: int | None = None,
        process_name: str | None = None,
        application_name: str | None = None,
        visible_only: bool = True,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        snap_direction: str | SnapDirection | None = None,
        force: bool = False,
        timeout_seconds: float = 6.0,
        dry_run: bool = False,
    ) -> WindowControlResultData:
        """Execute structured window manipulation action within bounded timeout."""
        await self._ensure_a_real_desktop_is_allowed(action_enum_value := (
            action.value if hasattr(action, "value") else str(action).lower()
        ))
        action_enum = WindowAction(action_enum_value)
        target_handle = handle if handle is not None else hwnd

        try:
            return await asyncio.wait_for(
                self._execute_internal(
                    action=action_enum,
                    target=target,
                    title=title,
                    hwnd=target_handle,
                    process_name=process_name,
                    application_name=application_name,
                    visible_only=visible_only,
                    x=x,
                    y=y,
                    width=width,
                    height=height,
                    snap_direction=snap_direction,
                    force=force,
                    dry_run=dry_run,
                ),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError as err:
            logger.error("Window operation '%s' timed out after %ss", action_enum.value, timeout_seconds)
            raise WindowOperationTimeoutError(f"Window operation timed out after {timeout_seconds}s") from err

    async def _execute_internal(
        self,
        action: WindowAction,
        target: str | int | None,
        title: str | None,
        hwnd: int | None,
        process_name: str | None,
        application_name: str | None,
        visible_only: bool,
        x: int | None,
        y: int | None,
        width: int | None,
        height: int | None,
        snap_direction: str | SnapDirection | None,
        force: bool,
        dry_run: bool,
    ) -> WindowControlResultData:
        """Internal execution worker."""
        # 1. Action: LIST
        if action == WindowAction.LIST:
            windows = await asyncio.to_thread(self.provider.list_windows, visible_only=visible_only)
            return WindowControlResultData(
                action=action.value,
                target=target,
                window=None,
                previous_state=None,
                current_state="LISTED",
                matched_windows=windows,
                status="COMPLETED",
                verified=True,
                message=f"Found {len(windows)} active desktop window(s).",
            )

        # 2. Action: ACTIVE
        if action == WindowAction.ACTIVE:
            active_win = await asyncio.to_thread(self.provider.get_active_window)
            if active_win:
                return WindowControlResultData(
                    action=action.value,
                    target=target,
                    window=active_win,
                    previous_state=active_win.state.value,
                    current_state=active_win.state.value,
                    matched_windows=[active_win],
                    status="COMPLETED",
                    verified=True,
                    message=f"Active foreground window is '{active_win.title}' (PID: {active_win.process_id}, App: {active_win.application_name}).",
                )
            return WindowControlResultData(
                action=action.value,
                target=target,
                window=None,
                previous_state=None,
                current_state="NONE",
                matched_windows=[],
                status="COMPLETED",
                verified=True,
                message="No active foreground window detected on desktop.",
            )

        # 3. Action: FIND
        if action == WindowAction.FIND:
            target_win, matched = await asyncio.to_thread(
                self.provider.find_window,
                target=target,
                title=title,
                hwnd=hwnd,
                process_name=process_name,
                application_name=application_name,
            )
            return WindowControlResultData(
                action=action.value,
                target=target or title or process_name or application_name or hwnd,
                window=target_win,
                previous_state=target_win.state.value,
                current_state=target_win.state.value,
                matched_windows=matched,
                status="COMPLETED",
                verified=True,
                message=f"Found window '{target_win.title}' (HWND: {target_win.hwnd}, PID: {target_win.process_id}).",
            )

        # 4. Locate target window for mutating actions
        target_win, matched = await asyncio.to_thread(
            self.provider.find_window,
            target=target,
            title=title,
            hwnd=hwnd,
            process_name=process_name,
            application_name=application_name,
        )

        prev_state = target_win.state.value

        if dry_run:
            return WindowControlResultData(
                action=action.value,
                target=target,
                window=target_win,
                previous_state=prev_state,
                current_state=prev_state,
                matched_windows=matched,
                status="COMPLETED",
                verified=True,
                message=f"Dry run: Would perform '{action.value}' on window '{target_win.title}' (HWND: {target_win.hwnd}).",
            )

        # 5. Execute Action
        target_hwnd = target_win.hwnd
        expected_rect: WindowRect | None = None

        if action == WindowAction.FOCUS:
            await asyncio.to_thread(self.provider.focus, target_hwnd)
        elif action == WindowAction.MINIMIZE:
            await asyncio.to_thread(self.provider.minimize, target_hwnd)
        elif action == WindowAction.MAXIMIZE:
            await asyncio.to_thread(self.provider.maximize, target_hwnd)
        elif action == WindowAction.RESTORE:
            await asyncio.to_thread(self.provider.restore, target_hwnd)
        elif action == WindowAction.CLOSE:
            await asyncio.to_thread(self.provider.close, target_hwnd, force=force)
        elif action == WindowAction.MOVE:
            if x is None or y is None:
                raise InvalidWindowCoordinatesError("Move action requires both 'x' and 'y' coordinates.")
            await asyncio.to_thread(self.provider.move, target_hwnd, x=x, y=y)
            if target_win.rect:
                expected_rect = WindowRect(
                    left=x,
                    top=y,
                    right=x + target_win.rect.width,
                    bottom=y + target_win.rect.height,
                    width=target_win.rect.width,
                    height=target_win.rect.height,
                )
        elif action == WindowAction.RESIZE:
            if width is None or height is None:
                raise InvalidWindowCoordinatesError("Resize action requires both 'width' and 'height'.")
            await asyncio.to_thread(self.provider.resize, target_hwnd, width=width, height=height, x=x, y=y)
            target_x = x if x is not None else (target_win.rect.left if target_win.rect else 0)
            target_y = y if y is not None else (target_win.rect.top if target_win.rect else 0)
            expected_rect = WindowRect(
                left=target_x,
                top=target_y,
                right=target_x + width,
                bottom=target_y + height,
                width=width,
                height=height,
            )
        elif action == WindowAction.SNAP:
            if not snap_direction:
                snap_direction = SnapDirection.LEFT
            await asyncio.to_thread(self.provider.snap, target_hwnd, direction=snap_direction)
        else:
            raise WindowOperationFailedError(f"Unsupported window action '{action.value}'.")

        # 6. Verify resulting state
        verified, curr_state, updated_info = await self.verifier.verify_action(
            action=action,
            hwnd=target_hwnd,
            expected_rect=expected_rect,
        )

        msg = f"Successfully performed '{action.value}' on window '{target_win.title}' (HWND: {target_hwnd})."

        return WindowControlResultData(
            action=action.value,
            target=target or title or process_name or application_name or target_hwnd,
            window=updated_info or target_win,
            previous_state=prev_state,
            current_state=curr_state,
            matched_windows=matched,
            status="COMPLETED",
            verified=verified,
            message=msg,
        )
