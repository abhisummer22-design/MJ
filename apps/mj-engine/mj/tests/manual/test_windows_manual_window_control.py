"""Real Windows host manual integration and verification tests for Phase 2.11 Windows Window Control."""

import asyncio
import sys
import pytest

from mj.tools.system.windows.models import SnapDirection, WindowAction
from mj.tools.system.windows.provider import WindowsWindowProvider
from mj.tools.system.windows.service import WindowsWindowService


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_list_and_active():
    """Enumerate real desktop windows and query active foreground window."""
    service = WindowsWindowService()
    windows = await service.list_windows(visible_only=True)

    assert len(windows) > 0
    active = await service.get_active_window()
    # Active window may be None if focus is transitioning, but if present it has metadata
    if active:
        assert active.hwnd > 0
        assert active.title is not None
        assert active.process_name is not None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_control_lifecycle():
    """Test real Windows window lifecycle (focus, snap, minimize, restore) on active desktop window."""
    service = WindowsWindowService()
    windows = await service.list_windows(visible_only=True)
    assert len(windows) > 0

    # Pick a non-system window
    target_win = next(
        (
            w
            for w in windows
            if w.title and w.rect and w.rect.width > 200 and w.rect.height > 200 and w.process_name.lower() not in {"explorer.exe", "dwm.exe", "sihost.exe", "systemsettings.exe", "applicationframehost.exe", "vlc.exe", "spotify.exe"}
        ),
        windows[0],
    )

    # 1. Action: find
    res_find = await service.execute_action(action=WindowAction.FIND, hwnd=target_win.hwnd)
    assert res_find.status == "COMPLETED"
    assert res_find.window.hwnd == target_win.hwnd

    # 2. Action: focus
    res_focus = await service.execute_action(action=WindowAction.FOCUS, hwnd=target_win.hwnd)
    assert res_focus.status == "COMPLETED"
    assert res_focus.verified is True

    # 3. Action: snap
    res_snap = await service.execute_action(
        action=WindowAction.SNAP,
        hwnd=target_win.hwnd,
        snap_direction=SnapDirection.RIGHT,
    )
    assert res_snap.status == "COMPLETED"
    assert res_snap.verified is True

    # 4. Action: minimize
    res_min = await service.execute_action(action=WindowAction.MINIMIZE, hwnd=target_win.hwnd)
    assert res_min.status == "COMPLETED"
    assert res_min.verified is True

    # 5. Action: restore
    res_restore = await service.execute_action(action=WindowAction.RESTORE, hwnd=target_win.hwnd)
    assert res_restore.status == "COMPLETED"
    assert res_restore.verified is True
