"""Native Windows OS Window Management Provider using Win32 APIs (Phase 2.11)."""

import ctypes
import ctypes.wintypes
import sys
from abc import ABC, abstractmethod
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.windows.errors import (
    AmbiguousWindowTargetError,
    InvalidWindowCoordinatesError,
    WindowAccessDeniedError,
    WindowNotFoundError,
    WindowOperationFailedError,
)
from mj.tools.system.windows.models import (
    SnapDirection,
    WindowAction,
    WindowInfo,
    WindowRect,
    WindowState,
)

logger = get_logger("mj.tools.system.windows.provider")

# System-critical processes protected against destructive closing
PROTECTED_SYSTEM_PROCESSES: frozenset[str] = frozenset(
    {
        "explorer.exe",
        "dwm.exe",
        "csrss.exe",
        "lsass.exe",
        "services.exe",
        "svchost.exe",
        "smss.exe",
        "wininit.exe",
        "winlogon.exe",
        "fontdrvhost.exe",
        "sihost.exe",
        "taskhostw.exe",
    }
)

# Win32 Constants
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_MINIMIZE = 6
SW_SHOWMINNOACTIVE = 7
SW_SHOWNA = 8
SW_RESTORE = 9
SW_SHOWDEFAULT = 10

WM_CLOSE = 0x0010
WM_SYSCOMMAND = 0x0112
SC_CLOSE = 0xF060

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

SPI_GETWORKAREA = 0x0030


class BaseWindowProvider(ABC):
    """Abstract contract for window providers."""

    @abstractmethod
    def list_windows(self, visible_only: bool = True) -> list[WindowInfo]:
        """Enumerate desktop windows."""

    @abstractmethod
    def get_active_window(self) -> WindowInfo | None:
        """Get currently active foreground window."""

    @abstractmethod
    def find_window(
        self,
        target: str | int | None = None,
        title: str | None = None,
        hwnd: int | None = None,
        process_name: str | None = None,
        application_name: str | None = None,
    ) -> tuple[WindowInfo, list[WindowInfo]]:
        """Locate target desktop window."""

    @abstractmethod
    def validate_handle(
        self, hwnd: int, expected_pid: int | None = None, expected_process_name: str | None = None
    ) -> bool:
        """Validate window handle existence and ownership."""

    @abstractmethod
    def focus(self, hwnd: int) -> bool:
        """Bring window to foreground."""

    @abstractmethod
    def minimize(self, hwnd: int) -> bool:
        """Minimize window."""

    @abstractmethod
    def maximize(self, hwnd: int) -> bool:
        """Maximize window."""

    @abstractmethod
    def restore(self, hwnd: int) -> bool:
        """Restore window to normal state."""

    @abstractmethod
    def close(self, hwnd: int, force: bool = False) -> bool:
        """Gracefully close window."""

    @abstractmethod
    def move(self, hwnd: int, x: int, y: int) -> bool:
        """Move window."""

    @abstractmethod
    def resize(
        self,
        hwnd: int,
        width: int,
        height: int,
        x: int | None = None,
        y: int | None = None,
    ) -> bool:
        """Resize window."""

    @abstractmethod
    def snap(self, hwnd: int, direction: SnapDirection | str) -> bool:
        """Snap window to zone."""


class WindowsWindowProvider(BaseWindowProvider):
    """Encapsulates native Win32 window APIs, enumeration, geometry manipulation, and safety checks."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" else None

    def _get_process_name_by_pid(self, pid: int) -> str:
        """Resolve process executable name from PID using psutil or fallback."""
        if pid <= 0:
            return "system.exe"
        try:
            import psutil

            proc = psutil.Process(pid)
            return proc.name().lower()
        except Exception:
            return "unknown.exe"

    def get_window_rect(self, hwnd: int) -> WindowRect | None:
        """Retrieve pixel coordinate rectangle for native window handle."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            return None

        rect = ctypes.wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None

        width = max(0, rect.right - rect.left)
        height = max(0, rect.bottom - rect.top)
        return WindowRect(
            left=rect.left,
            top=rect.top,
            right=rect.right,
            bottom=rect.bottom,
            width=width,
            height=height,
        )

    def get_window_info(self, hwnd: int) -> WindowInfo | None:
        """Inspect and construct detailed WindowInfo metadata for HWND."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            return None

        # Title
        length = self._user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 2)
        self._user32.GetWindowTextW(hwnd, buf, length + 2)
        title = buf.value.strip()

        # Class Name
        cls_buf = ctypes.create_unicode_buffer(256)
        self._user32.GetClassNameW(hwnd, cls_buf, 256)
        class_name = cls_buf.value.strip() or None

        # PID
        pid = ctypes.wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process_id = pid.value
        process_name = self._get_process_name_by_pid(process_id)

        is_visible = bool(self._user32.IsWindowVisible(hwnd))
        is_enabled = bool(self._user32.IsWindowEnabled(hwnd))
        is_minimized = bool(self._user32.IsIconic(hwnd))
        is_maximized = bool(self._user32.IsZoomed(hwnd))
        foreground_hwnd = self._user32.GetForegroundWindow()
        is_foreground = hwnd == foreground_hwnd

        rect = self.get_window_rect(hwnd)

        # Compute normalized state
        if is_minimized:
            norm_state = WindowState.MINIMIZED
        elif is_maximized:
            norm_state = WindowState.MAXIMIZED
        else:
            norm_state = WindowState.NORMAL

        clean_app = process_name.lower().replace(".exe", "").capitalize() if process_name else "Application"

        return WindowInfo(
            window_id=f"win_{hwnd}",
            handle=hwnd,
            hwnd=hwnd,
            title=title,
            process_id=process_id,
            process_name=process_name,
            application_name=clean_app,
            state=norm_state,
            is_active=is_foreground,
            is_foreground=is_foreground,
            visible=is_visible,
            is_visible=is_visible,
            is_minimized=is_minimized,
            is_maximized=is_maximized,
            enabled=is_enabled,
            class_name=class_name,
            rect=rect,
            x=rect.left if rect else None,
            y=rect.top if rect else None,
            width=rect.width if rect else None,
            height=rect.height if rect else None,
        )

    def _ensure_desktop_station(self) -> None:
        """Attach process/thread to user's interactive desktop window station (WinSta0\\default) if needed."""
        if not self._user32:
            return
        try:
            hwinsta = self._user32.OpenWindowStationW("WinSta0", False, 0x10000000)  # MAXIMUM_ALLOWED
            if hwinsta:
                self._user32.SetProcessWindowStation(hwinsta)
                hdesk = self._user32.OpenDesktopW("default", 0, False, 0x10000000)
                if hdesk:
                    self._user32.SetThreadDesktop(hdesk)
        except Exception as err:
            logger.debug("Desktop station attachment warning: %s", err)

    def validate_handle(
        self, hwnd: int, expected_pid: int | None = None, expected_process_name: str | None = None
    ) -> bool:
        """Verify that HWND is currently valid and still belongs to expected process."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            return False
        if expected_pid is not None or expected_process_name is not None:
            pid = ctypes.wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if expected_pid is not None and pid.value != expected_pid:
                return False
            if expected_process_name is not None:
                proc_name = self._get_process_name_by_pid(pid.value)
                if expected_process_name.lower() not in proc_name.lower():
                    return False
        return True

    def get_active_window(self) -> WindowInfo | None:
        """Retrieve metadata for the currently active/foreground desktop window."""
        if not self._user32:
            return None
        self._ensure_desktop_station()
        fg_hwnd = self._user32.GetForegroundWindow()
        if not fg_hwnd or not self._user32.IsWindow(fg_hwnd):
            return None
        return self.get_window_info(fg_hwnd)

    def list_windows(self, visible_only: bool = True) -> list[WindowInfo]:
        """Enumerate top-level Windows desktop windows adhering to visibility policy."""
        if not self._user32:
            return []

        self._ensure_desktop_station()

        results: list[WindowInfo] = []
        seen_hwnds: set[int] = set()

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def enum_callback(hwnd: int, lparam: int) -> bool:
            if hwnd in seen_hwnds:
                return True
            seen_hwnds.add(hwnd)

            if visible_only:
                if not self._user32.IsWindowVisible(hwnd):
                    return True
                # Skip zero-sized window boundaries
                rect = ctypes.wintypes.RECT()
                if not self._user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return True
                if (rect.right - rect.left) <= 0 or (rect.bottom - rect.top) <= 0:
                    return True

            info = self.get_window_info(hwnd)
            if not info:
                return True

            # If title is empty but window is visible and has a process name, fallback to friendly app name
            if not info.title and info.process_name:
                clean_proc = info.process_name.lower().replace(".exe", "").capitalize()
                info.title = clean_proc

            if info.title:
                # Filter internal Windows utility and hidden shell components
                if info.title in {
                    "Program Manager",
                    "Default IME",
                    "MSCTFIME UI",
                    "DesktopWindowXamlSource",
                    "DDE Server Window",
                    "Task Switching",
                    "Windows Shell Experience Host",
                }:
                    return True
                results.append(info)
            return True

        hdesk = self._user32.OpenDesktopW("default", 0, False, 0x10000000)
        cb = WNDENUMPROC(enum_callback)
        if hdesk:
            self._user32.EnumDesktopWindows(hdesk, cb, 0)
        else:
            self._user32.EnumWindows(cb, 0)
        return results

    def find_window(
        self,
        target: str | int | None = None,
        title: str | None = None,
        hwnd: int | None = None,
        process_name: str | None = None,
        application_name: str | None = None,
    ) -> tuple[WindowInfo, list[WindowInfo]]:
        """Deterministically locate a target desktop window.

        Returns tuple of (matched_window, all_matching_candidates).
        Raises WindowNotFoundError or AmbiguousWindowTargetError on ambiguous matches.
        """
        if not self._user32:
            raise WindowOperationFailedError("Windows window management requires win32 host platform.")

        self._ensure_desktop_station()

        # 1. Direct HWND lookup
        if hwnd is not None:
            if not self._user32.IsWindow(hwnd):
                raise WindowNotFoundError(target=f"HWND:{hwnd}")
            info = self.get_window_info(hwnd)
            if not info:
                raise WindowNotFoundError(target=f"HWND:{hwnd}")
            return info, [info]

        if isinstance(target, int):
            return self.find_window(hwnd=target)

        query = (title or (str(target) if target is not None else "")).strip().lower()
        proc_filter = (process_name or "").strip().lower()
        app_filter = (application_name or "").strip().lower()

        if not query and not proc_filter and not app_filter:
            raise WindowNotFoundError(target="<empty target>")

        windows = self.list_windows(visible_only=True)
        if not windows:
            raise WindowNotFoundError(target=target or title or process_name)

        # 2. Filter candidates by process or app if specified
        candidates = windows
        if proc_filter:
            candidates = [w for w in candidates if proc_filter in w.process_name.lower()]
        if app_filter:
            candidates = [w for w in candidates if app_filter in w.application_name.lower()]

        if not query:
            if not candidates:
                raise WindowNotFoundError(target=process_name or application_name)
            return candidates[0], candidates

        # 3. Deterministic Match Ranking Strategy:
        # Tier 1: Exact title match
        exact_matches = [w for w in candidates if w.title.strip().lower() == query]
        if len(exact_matches) == 1:
            return exact_matches[0], exact_matches
        if len(exact_matches) > 1:
            fg = next((w for w in exact_matches if w.is_foreground), exact_matches[0])
            return fg, exact_matches

        # Tier 2: Exact application name match
        app_matches = [w for w in candidates if w.application_name.strip().lower() == query]
        if len(app_matches) == 1:
            return app_matches[0], app_matches
        if len(app_matches) > 1:
            fg = next((w for w in app_matches if w.is_foreground), app_matches[0])
            return fg, app_matches

        # Tier 3: Process name exact match (e.g. "notepad" -> "notepad.exe")
        proc_exact = [w for w in candidates if w.process_name.lower() in {query, f"{query}.exe"}]
        if len(proc_exact) == 1:
            return proc_exact[0], proc_exact
        if len(proc_exact) > 1:
            fg = next((w for w in proc_exact if w.is_foreground), proc_exact[0])
            return fg, proc_exact

        # Tier 4: Strong title prefix match
        prefix_matches = [w for w in candidates if w.title.strip().lower().startswith(query)]
        if len(prefix_matches) == 1:
            return prefix_matches[0], prefix_matches
        if len(prefix_matches) > 1:
            unique_procs = {w.process_name.lower() for w in prefix_matches}
            if len(unique_procs) == 1:
                fg = next((w for w in prefix_matches if w.is_foreground), prefix_matches[0])
                return fg, prefix_matches
            raise AmbiguousWindowTargetError(target=query, candidates=[w.title for w in prefix_matches])

        # Tier 5: Title substring match
        substring_matches = [w for w in candidates if query in w.title.strip().lower()]
        if len(substring_matches) == 1:
            return substring_matches[0], substring_matches
        if len(substring_matches) > 1:
            unique_procs = {w.process_name.lower() for w in substring_matches}
            if len(unique_procs) == 1:
                fg = next((w for w in substring_matches if w.is_foreground), substring_matches[0])
                return fg, substring_matches
            raise AmbiguousWindowTargetError(target=query, candidates=[w.title for w in substring_matches])

        # Tier 6: Process substring match
        proc_matches = [w for w in windows if query in w.process_name.lower()]
        if len(proc_matches) == 1:
            return proc_matches[0], proc_matches
        if len(proc_matches) > 1:
            unique_procs = {w.process_name.lower() for w in proc_matches}
            if len(unique_procs) == 1:
                return proc_matches[0], proc_matches
            raise AmbiguousWindowTargetError(target=query, candidates=[w.title for w in proc_matches])

        raise WindowNotFoundError(target=target or title or process_name)

    def focus(self, hwnd: int) -> bool:
        """Bring window to foreground and activate keyboard input."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)

        self._ensure_desktop_station()

        # If minimized, restore first
        if self._user32.IsIconic(hwnd):
            self._user32.ShowWindow(hwnd, SW_RESTORE)

        self._user32.ShowWindow(hwnd, SW_SHOW)
        self._user32.BringWindowToTop(hwnd)

        # AllowSetForegroundWindow
        pid = ctypes.wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            self._user32.AllowSetForegroundWindow(pid.value)
        except Exception:
            pass

        # AttachThreadInput for foreground activation
        kernel32 = ctypes.windll.kernel32
        curr_tid = kernel32.GetCurrentThreadId()
        fg_hwnd = self._user32.GetForegroundWindow()
        fg_tid = self._user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

        attached = False
        if fg_tid and fg_tid != curr_tid:
            try:
                attached = bool(self._user32.AttachThreadInput(curr_tid, fg_tid, True))
            except Exception:
                attached = False

        try:
            res = bool(self._user32.SetForegroundWindow(hwnd))
        finally:
            if attached:
                try:
                    self._user32.AttachThreadInput(curr_tid, fg_tid, False)
                except Exception:
                    pass

        return res or bool(self._user32.IsWindow(hwnd))

    def minimize(self, hwnd: int) -> bool:
        """Minimize target window to taskbar."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)
        return bool(self._user32.ShowWindow(hwnd, SW_MINIMIZE))

    def maximize(self, hwnd: int) -> bool:
        """Maximize target window to fill desktop display."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)
        return bool(self._user32.ShowWindow(hwnd, SW_MAXIMIZE))

    def restore(self, hwnd: int) -> bool:
        """Restore target window to its normal (non-maximized, non-minimized) state."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)
        return bool(self._user32.ShowWindow(hwnd, SW_RESTORE))

    def close(self, hwnd: int, force: bool = False) -> bool:
        """Gracefully close target application window with safety gating.

        Strictly posts WM_CLOSE message. Never invokes process termination / kill.
        """
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)

        info = self.get_window_info(hwnd)
        if info and info.process_name.lower() in PROTECTED_SYSTEM_PROCESSES:
            raise WindowAccessDeniedError(
                f"Closing system-critical process '{info.process_name}' is forbidden for operating system safety."
            )

        # Standard graceful close message
        return bool(self._user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))

    def move(self, hwnd: int, x: int, y: int) -> bool:
        """Move target window to specified (x, y) coordinates preserving current dimensions."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)

        if self._user32.IsIconic(hwnd) or self._user32.IsZoomed(hwnd):
            self._user32.ShowWindow(hwnd, SW_RESTORE)

        rect = self.get_window_rect(hwnd)
        if not rect:
            raise WindowOperationFailedError("Cannot read window rect before moving.")

        return bool(
            self._user32.SetWindowPos(
                hwnd,
                0,
                int(x),
                int(y),
                0,
                0,
                SWP_NOSIZE | SWP_NOZORDER | SWP_SHOWWINDOW,
            )
        )

    def resize(
        self,
        hwnd: int,
        width: int,
        height: int,
        x: int | None = None,
        y: int | None = None,
    ) -> bool:
        """Resize target window dimensions in pixels."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)

        if width < 50 or height < 50:
            raise InvalidWindowCoordinatesError(f"Window dimensions too small ({width}x{height}, minimum 50x50).")

        if self._user32.IsIconic(hwnd) or self._user32.IsZoomed(hwnd):
            self._user32.ShowWindow(hwnd, SW_RESTORE)

        rect = self.get_window_rect(hwnd)
        if not rect:
            raise WindowOperationFailedError("Cannot read window rect before resizing.")

        target_x = int(x) if x is not None else rect.left
        target_y = int(y) if y is not None else rect.top

        return bool(
            self._user32.MoveWindow(
                hwnd,
                target_x,
                target_y,
                int(width),
                int(height),
                True,
            )
        )

    def snap(self, hwnd: int, direction: SnapDirection | str) -> bool:
        """Snap / tile target window to standard desktop zones (half, quadrant)."""
        if not self._user32 or not self._user32.IsWindow(hwnd):
            raise WindowNotFoundError(target=hwnd)

        if isinstance(direction, str):
            direction = SnapDirection(direction.lower())

        if self._user32.IsIconic(hwnd) or self._user32.IsZoomed(hwnd):
            self._user32.ShowWindow(hwnd, SW_RESTORE)

        # Get work area (excludes taskbar)
        work_rect = ctypes.wintypes.RECT()
        if not self._user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(work_rect), 0):
            raise WindowOperationFailedError("Failed to query monitor work area for snapping.")

        work_w = work_rect.right - work_rect.left
        work_h = work_rect.bottom - work_rect.top
        work_x = work_rect.left
        work_y = work_rect.top

        half_w = work_w // 2
        half_h = work_h // 2

        if direction == SnapDirection.LEFT:
            x, y, w, h = work_x, work_y, half_w, work_h
        elif direction == SnapDirection.RIGHT:
            x, y, w, h = work_x + half_w, work_y, half_w, work_h
        elif direction == SnapDirection.TOP:
            x, y, w, h = work_x, work_y, work_w, half_h
        elif direction == SnapDirection.BOTTOM:
            x, y, w, h = work_x, work_y + half_h, work_w, half_h
        elif direction == SnapDirection.TOP_LEFT:
            x, y, w, h = work_x, work_y, half_w, half_h
        elif direction == SnapDirection.TOP_RIGHT:
            x, y, w, h = work_x + half_w, work_y, half_w, half_h
        elif direction == SnapDirection.BOTTOM_LEFT:
            x, y, w, h = work_x, work_y + half_h, half_w, half_h
        elif direction == SnapDirection.BOTTOM_RIGHT:
            x, y, w, h = work_x + half_w, work_y + half_h, half_w, half_h
        else:
            raise WindowOperationFailedError(f"Unsupported snap direction '{direction}'.")

        return bool(self._user32.MoveWindow(hwnd, x, y, w, h, True))


class FakeWindowProvider(BaseWindowProvider):
    """Deterministic in-memory window provider for automated tests and multi-platform simulation."""

    def __init__(self, predefined_windows: list[WindowInfo] | None = None) -> None:
        self._windows: dict[int, WindowInfo] = {}
        defaults = predefined_windows or [
            WindowInfo(
                hwnd=1001,
                handle=1001,
                title="Untitled - Notepad",
                process_id=2001,
                process_name="notepad.exe",
                application_name="Notepad",
                is_visible=True,
                is_foreground=True,
                is_active=True,
                state=WindowState.NORMAL,
                rect=WindowRect(left=100, top=100, right=900, bottom=700, width=800, height=600),
            ),
            WindowInfo(
                hwnd=1002,
                handle=1002,
                title="Google Chrome",
                process_id=2002,
                process_name="chrome.exe",
                application_name="Chrome",
                is_visible=True,
                is_foreground=False,
                is_active=False,
                state=WindowState.NORMAL,
                rect=WindowRect(left=50, top=50, right=1250, bottom=850, width=1200, height=800),
            ),
            WindowInfo(
                hwnd=1003,
                handle=1003,
                title="Visual Studio Code",
                process_id=2003,
                process_name="code.exe",
                application_name="Code",
                is_visible=True,
                is_foreground=False,
                is_active=False,
                state=WindowState.NORMAL,
                rect=WindowRect(left=200, top=200, right=1400, bottom=1000, width=1200, height=800),
            ),
        ]
        for w in defaults:
            self._windows[w.hwnd] = w.model_copy(deep=True)

    def list_windows(self, visible_only: bool = True) -> list[WindowInfo]:
        if visible_only:
            return [w for w in self._windows.values() if w.visible]
        return list(self._windows.values())

    def get_active_window(self) -> WindowInfo | None:
        for w in self._windows.values():
            if w.is_active or w.is_foreground:
                return w
        return next(iter(self._windows.values()), None)

    def validate_handle(
        self, hwnd: int, expected_pid: int | None = None, expected_process_name: str | None = None
    ) -> bool:
        if hwnd not in self._windows:
            return False
        win = self._windows[hwnd]
        if expected_pid is not None and win.process_id != expected_pid:
            return False
        if expected_process_name is not None and expected_process_name.lower() not in win.process_name.lower():
            return False
        return True

    def find_window(
        self,
        target: str | int | None = None,
        title: str | None = None,
        hwnd: int | None = None,
        process_name: str | None = None,
        application_name: str | None = None,
    ) -> tuple[WindowInfo, list[WindowInfo]]:
        if hwnd is not None:
            if hwnd not in self._windows:
                raise WindowNotFoundError(target=f"HWND:{hwnd}")
            return self._windows[hwnd], [self._windows[hwnd]]

        if isinstance(target, int):
            return self.find_window(hwnd=target)

        query = (title or (str(target) if target is not None else "")).strip().lower()
        proc = (process_name or "").strip().lower()
        app = (application_name or "").strip().lower()

        if not query and not proc and not app:
            raise WindowNotFoundError(target="<empty target>")

        candidates = list(self._windows.values())
        if proc:
            candidates = [w for w in candidates if proc in w.process_name.lower()]
        if app:
            candidates = [w for w in candidates if app in w.application_name.lower()]

        if not query:
            if not candidates:
                raise WindowNotFoundError(target=process_name or application_name)
            return candidates[0], candidates

        # Match tiers
        exact = [w for w in candidates if w.title.strip().lower() == query]
        if len(exact) == 1:
            return exact[0], exact
        if len(exact) > 1:
            return exact[0], exact

        app_m = [w for w in candidates if w.application_name.lower() == query]
        if len(app_m) == 1:
            return app_m[0], app_m

        prefix = [w for w in candidates if w.title.strip().lower().startswith(query)]
        if len(prefix) == 1:
            return prefix[0], prefix
        if len(prefix) > 1:
            unique_procs = {w.process_name.lower() for w in prefix}
            if len(unique_procs) > 1:
                raise AmbiguousWindowTargetError(target=query, candidates=[w.title for w in prefix])
            return prefix[0], prefix

        sub = [w for w in candidates if query in w.title.strip().lower()]
        if len(sub) == 1:
            return sub[0], sub
        if len(sub) > 1:
            unique_procs = {w.process_name.lower() for w in sub}
            if len(unique_procs) > 1:
                raise AmbiguousWindowTargetError(target=query, candidates=[w.title for w in sub])
            return sub[0], sub

        proc_m = [w for w in candidates if query in w.process_name.lower()]
        if len(proc_m) == 1:
            return proc_m[0], proc_m

        raise WindowNotFoundError(target=target or title or process_name)

    def focus(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        for h, w in self._windows.items():
            w.is_active = h == hwnd
            w.is_foreground = h == hwnd
        self._windows[hwnd].is_minimized = False
        return True

    def minimize(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        w = self._windows[hwnd]
        w.is_minimized = True
        w.is_maximized = False
        w.is_active = False
        w.is_foreground = False
        w.state = WindowState.MINIMIZED
        return True

    def maximize(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        w = self._windows[hwnd]
        w.is_maximized = True
        w.is_minimized = False
        w.state = WindowState.MAXIMIZED
        return True

    def restore(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        w = self._windows[hwnd]
        w.is_maximized = False
        w.is_minimized = False
        w.state = WindowState.NORMAL
        return True

    def close(self, hwnd: int, force: bool = False) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        w = self._windows[hwnd]
        if w.process_name.lower() in PROTECTED_SYSTEM_PROCESSES:
            raise WindowAccessDeniedError(f"Closing system process '{w.process_name}' is forbidden.")
        del self._windows[hwnd]
        return True

    def move(self, hwnd: int, x: int, y: int) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        w = self._windows[hwnd]
        if w.rect:
            w.rect.left = x
            w.rect.top = y
            w.rect.right = x + w.rect.width
            w.rect.bottom = y + w.rect.height
            w.x = x
            w.y = y
        return True

    def resize(
        self,
        hwnd: int,
        width: int,
        height: int,
        x: int | None = None,
        y: int | None = None,
    ) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        if width < 50 or height < 50:
            raise InvalidWindowCoordinatesError(f"Dimensions too small ({width}x{height}).")
        w = self._windows[hwnd]
        cur_x = x if x is not None else (w.rect.left if w.rect else 0)
        cur_y = y if y is not None else (w.rect.top if w.rect else 0)
        w.rect = WindowRect(left=cur_x, top=cur_y, right=cur_x + width, bottom=cur_y + height, width=width, height=height)
        w.x, w.y, w.width, w.height = cur_x, cur_y, width, height
        return True

    def snap(self, hwnd: int, direction: SnapDirection | str) -> bool:
        if hwnd not in self._windows:
            raise WindowNotFoundError(target=hwnd)
        return True
