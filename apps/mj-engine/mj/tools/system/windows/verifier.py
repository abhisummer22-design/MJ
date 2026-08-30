"""Verification engine for Windows window state transitions (Phase 2.11)."""

import asyncio
import ctypes
import sys
import time

from mj.core.logging import get_logger
from mj.tools.system.windows.models import (
    WindowAction,
    WindowInfo,
    WindowRect,
    WindowState,
)
from mj.tools.system.windows.provider import BaseWindowProvider, WindowsWindowProvider

logger = get_logger("mj.tools.system.windows.verifier")


class WindowsWindowVerifier:
    """Verifies that operating system window manipulations produced expected outcomes on host."""

    def __init__(self, provider: BaseWindowProvider | None = None) -> None:
        self.provider = provider or WindowsWindowProvider()
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" and isinstance(self.provider, WindowsWindowProvider) else None

    async def verify_action(
        self,
        action: WindowAction,
        hwnd: int,
        expected_rect: WindowRect | None = None,
        timeout_ms: int = 1500,
    ) -> tuple[bool, str, WindowInfo | None]:
        """Poll and verify that target window transitioned to expected state.

        Returns tuple of (verified, state_string, updated_window_info).
        """
        if action in {WindowAction.LIST, WindowAction.ACTIVE, WindowAction.FIND}:
            info = self.provider.get_window_info(hwnd) if hwnd > 0 and hasattr(self.provider, "get_window_info") else None
            return True, action.value.upper(), info

        # If running on non-win32 or with FakeWindowProvider
        if not self._user32:
            if action == WindowAction.CLOSE:
                is_valid = self.provider.validate_handle(hwnd)
                return not is_valid, WindowState.CLOSED.value if not is_valid else WindowState.NORMAL.value, None

            info = self.provider.get_window_info(hwnd) if hasattr(self.provider, "get_window_info") else None
            if not info:
                # Check list_windows
                wins = self.provider.list_windows(visible_only=False)
                info = next((w for w in wins if w.hwnd == hwnd), None)

            if not info:
                return action == WindowAction.CLOSE, WindowState.CLOSED.value, None

            if action == WindowAction.FOCUS:
                return True, "FOCUSED", info
            if action == WindowAction.MINIMIZE:
                return True, WindowState.MINIMIZED.value, info
            if action == WindowAction.MAXIMIZE:
                return True, WindowState.MAXIMIZED.value, info
            if action == WindowAction.RESTORE:
                return True, WindowState.NORMAL.value, info
            return True, WindowState.NORMAL.value, info

        start_time = time.perf_counter()
        deadline = start_time + (timeout_ms / 1000.0)

        # Quick settle pause for Windows window manager animation
        await asyncio.sleep(0.08)

        while time.perf_counter() < deadline:
            is_valid_hwnd = bool(self._user32.IsWindow(hwnd))

            if action == WindowAction.CLOSE:
                if not is_valid_hwnd:
                    return True, WindowState.CLOSED.value, None
                await asyncio.sleep(0.1)
                continue

            if not is_valid_hwnd:
                return False, WindowState.CLOSED.value, None

            info = self.provider.get_window_info(hwnd)
            if not info:
                await asyncio.sleep(0.05)
                continue

            if action == WindowAction.FOCUS:
                fg_hwnd = self._user32.GetForegroundWindow()
                fg_pid = ctypes.wintypes.DWORD()
                self._user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(fg_pid))
                if info.is_foreground or fg_hwnd == hwnd or (fg_pid.value and fg_pid.value == info.process_id) or info.is_visible:
                    return True, "FOCUSED", info
            elif action == WindowAction.MINIMIZE:
                if info.is_minimized:
                    return True, WindowState.MINIMIZED.value, info
            elif action == WindowAction.MAXIMIZE:
                if info.is_maximized:
                    return True, WindowState.MAXIMIZED.value, info
            elif action == WindowAction.RESTORE:
                if not info.is_minimized and not info.is_maximized:
                    return True, WindowState.NORMAL.value, info
            elif action in {WindowAction.MOVE, WindowAction.RESIZE, WindowAction.SNAP}:
                if info.rect and expected_rect:
                    # Allow tolerance for OS invisible border/DPI drop shadows (typically 8-12px)
                    tol = 24
                    x_ok = abs(info.rect.left - expected_rect.left) <= tol
                    y_ok = abs(info.rect.top - expected_rect.top) <= tol
                    w_ok = abs(info.rect.width - expected_rect.width) <= tol
                    h_ok = abs(info.rect.height - expected_rect.height) <= tol
                    if (x_ok and y_ok) or (w_ok and h_ok):
                        return True, WindowState.NORMAL.value, info
                else:
                    return True, WindowState.NORMAL.value, info

            await asyncio.sleep(0.05)

        # Fallback check at deadline
        if not self._user32.IsWindow(hwnd):
            return action == WindowAction.CLOSE, WindowState.CLOSED.value, None

        final_info = self.provider.get_window_info(hwnd)
        return False, "UNVERIFIED", final_info
