"""Real Windows host manual integration tests for Phase 2.11 / P1-2 Window Operations."""

import asyncio
import os
import signal
import subprocess
import sys
import pytest

from mj.tools.system.windows.models import SnapDirection, WindowAction
from mj.tools.system.windows.provider import WindowsWindowProvider
from mj.tools.system.windows.service import WindowsWindowService


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_list_windows():
    """Enumerate actual active visible windows on host."""
    service = WindowsWindowService()
    windows = await service.list_windows(visible_only=True)

    assert len(windows) > 0
    titles = [w.title for w in windows if w.title]
    assert len(titles) > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_window_operations_lifecycle():
    """Test real window operations lifecycle (focus, snap, minimize, restore) on active desktop window."""
    service = WindowsWindowService()
    windows = await service.list_windows(visible_only=True)
    assert len(windows) > 0

    # Pick first non-protected user window with valid title and size
    target_win = next(
        (
            w
            for w in windows
            if w.title and w.rect and w.rect.width > 200 and w.rect.height > 200 and w.process_name.lower() not in {"explorer.exe", "dwm.exe"}
        ),
        windows[0],
    )

    # 1. Focus
    res_focus = await service.execute_action(action=WindowAction.FOCUS, hwnd=target_win.hwnd)
    assert res_focus.status == "COMPLETED"
    assert res_focus.verified is True
    assert res_focus.window.hwnd == target_win.hwnd

    # 2. Snap Left
    res_snap = await service.execute_action(
        action=WindowAction.SNAP,
        hwnd=target_win.hwnd,
        snap_direction=SnapDirection.LEFT,
    )
    assert res_snap.status == "COMPLETED"
    assert res_snap.verified is True

    # 3. Minimize
    res_min = await service.execute_action(action=WindowAction.MINIMIZE, hwnd=target_win.hwnd)
    assert res_min.status == "COMPLETED"
    assert res_min.verified is True

    # 4. Restore
    res_restore = await service.execute_action(action=WindowAction.RESTORE, hwnd=target_win.hwnd)
    assert res_restore.status == "COMPLETED"
    assert res_restore.verified is True
