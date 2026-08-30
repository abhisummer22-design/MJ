"""Unit tests for Windows Window Management (Phase 2.11 / P1-2)."""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.main import create_app
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.capabilities import CapabilityRegistry
from mj.tools.system.models import CapabilityState
from mj.tools.system.window_operations import (
    CloseWindowTool,
    FocusWindowTool,
    MaximizeWindowTool,
    MinimizeWindowTool,
    RestoreWindowTool,
    SnapWindowTool,
    WindowOperationsTool,
)
from mj.tools.system.windows.errors import (
    AmbiguousWindowTargetError,
    InvalidWindowCoordinatesError,
    WindowAccessDeniedError,
    WindowNotFoundError,
)
from mj.tools.system.windows.models import (
    SnapDirection,
    WindowAction,
    WindowInfo,
    WindowOperationsArgs,
    WindowRect,
    WindowState,
)
from mj.tools.system.windows.provider import WindowsWindowProvider
from mj.tools.system.windows.service import WindowsWindowService
from mj.tools.system.windows.verifier import WindowsWindowVerifier


# ==========================================
# 1. Argument Normalization & Validation
# ==========================================


def test_window_args_normalization_and_aliases():
    """Verify action aliases and target aliases normalize correctly."""
    # Aliases
    a1 = WindowOperationsArgs(action="activate", window_target="Notepad")
    assert a1.action == WindowAction.FOCUS
    assert a1.target == "Notepad"

    a2 = WindowOperationsArgs(action="min", target="Chrome")
    assert a2.action == WindowAction.MINIMIZE

    a3 = WindowOperationsArgs(action="bada", target="VSCode")
    assert a3.action == WindowAction.MAXIMIZE

    a4 = WindowOperationsArgs(action="band", target="Calculator")
    assert a4.action == WindowAction.CLOSE

    a5 = WindowOperationsArgs(action="tile", target="Terminal", direction="left_half")
    assert a5.action == WindowAction.SNAP
    assert a5.snap_direction == SnapDirection.LEFT

    # HWND numeric string normalization
    a6 = WindowOperationsArgs(action="focus", target="123456")
    assert a6.hwnd == 123456


def test_window_args_invalid_action():
    """Reject invalid action string."""
    with pytest.raises(ValueError, match="Invalid window action"):
        WindowOperationsArgs(action="destroy_everything", target="test")


def test_window_args_invalid_snap_direction():
    """Reject invalid snap direction."""
    with pytest.raises(ValueError, match="Invalid snap direction"):
        WindowOperationsArgs(action="snap", target="test", snap_direction="diagonal_up")


# ==========================================
# 2. Window Provider & Matching Strategy
# ==========================================


def test_window_provider_matching_tiers():
    """Verify exact match, prefix match, substring match, and ambiguity checks."""
    provider = WindowsWindowProvider()

    mock_windows = [
        WindowInfo(hwnd=101, title="Untitled - Notepad", process_id=1001, process_name="notepad.exe"),
        WindowInfo(hwnd=102, title="Google Chrome", process_id=1002, process_name="chrome.exe"),
        WindowInfo(hwnd=103, title="Settings", process_id=1003, process_name="systemsettings.exe"),
        WindowInfo(hwnd=104, title="VS Code - project", process_id=1004, process_name="code.exe"),
        WindowInfo(hwnd=105, title="VS Code - notes", process_id=1005, process_name="other_editor.exe"),
    ]

    with patch.object(provider, "list_windows", return_value=mock_windows), patch.object(provider, "_user32") as mock_user32:
        mock_user32.IsWindow.return_value = True

        # Tier 1: Exact match
        win, _ = provider.find_window(target="Google Chrome")
        assert win.hwnd == 102

        # Tier 2: Prefix match
        win_pre, _ = provider.find_window(target="Untitled")
        assert win_pre.hwnd == 101

        # Tier 4: Process name match
        win_proc, _ = provider.find_window(target="notepad")
        assert win_proc.hwnd == 101

        # Ambiguous match across different processes
        with pytest.raises(AmbiguousWindowTargetError) as exc_info:
            provider.find_window(target="VS Code")
        assert "Multiple windows matched" in str(exc_info.value)

        # Not found
        with pytest.raises(WindowNotFoundError):
            provider.find_window(target="Nonexistent App Window 9999")


def test_window_provider_protected_process_closing():
    """Closing critical system process raises WindowAccessDeniedError."""
    provider = WindowsWindowProvider()
    protected_win = WindowInfo(hwnd=1, title="Taskbar", process_id=4, process_name="explorer.exe")

    with patch.object(provider, "get_window_info", return_value=protected_win), patch.object(provider, "_user32") as mock_u32:
        mock_u32.IsWindow.return_value = True
        with pytest.raises(WindowAccessDeniedError, match="Closing system-critical process"):
            provider.close(hwnd=1)


# ==========================================
# 3. Window Service & Verification
# ==========================================


@pytest.mark.asyncio
async def test_window_service_execution_flow():
    """WindowService coordinates provider action and verifier state."""
    provider = WindowsWindowProvider()
    verifier = WindowsWindowVerifier(provider)
    service = WindowsWindowService(provider, verifier)

    test_win = WindowInfo(
        hwnd=200,
        title="Test Document - Notepad",
        process_id=2000,
        process_name="notepad.exe",
        is_visible=True,
        is_minimized=False,
        is_maximized=False,
        is_foreground=False,
        rect=WindowRect(left=100, top=100, right=500, bottom=400, width=400, height=300),
    )

    with (
        patch.object(provider, "find_window", return_value=(test_win, [test_win])),
        patch.object(provider, "focus", return_value=True) as mock_focus,
        patch.object(verifier, "verify_action", new_callable=AsyncMock) as mock_verify,
    ):
        mock_verify.return_value = (True, "FOCUSED", test_win)

        res = await service.execute_action(action="focus", target="Notepad")

        assert res.status == "COMPLETED"
        assert res.verified is True
        assert res.action == "focus"
        assert res.window.hwnd == 200
        mock_focus.assert_called_once_with(200)


@pytest.mark.asyncio
async def test_window_service_dry_run():
    """Dry run returns planned changes without invoking native mutating calls."""
    provider = WindowsWindowProvider()
    service = WindowsWindowService(provider)

    test_win = WindowInfo(
        hwnd=300,
        title="Calculator",
        process_id=3000,
        process_name="calc.exe",
    )

    with (
        patch.object(provider, "find_window", return_value=(test_win, [test_win])),
        patch.object(provider, "minimize") as mock_min,
    ):
        res = await service.execute_action(action="minimize", target="Calculator", dry_run=True)
        assert res.status == "COMPLETED"
        assert "Dry run" in res.message
        mock_min.assert_not_called()


# ==========================================
# 4. Tool Registry & Tool Classes
# ==========================================


@pytest.mark.asyncio
async def test_window_tools_registered_in_default_registry():
    """Verify window tools are in default registry with proper schemas and risk levels."""
    reg = get_default_tool_registry()

    assert reg.has("system.window_operations")
    assert reg.has("system.focus_window")
    assert reg.has("system.minimize_window")
    assert reg.has("system.maximize_window")
    assert reg.has("system.restore_window")
    assert reg.has("system.close_window")
    assert reg.has("system.snap_window")

    close_tool = reg.get("system.close_window")
    assert close_tool.risk_level == RiskLevel.MEDIUM

    focus_tool = reg.get("system.focus_window")
    assert focus_tool.risk_level == RiskLevel.LOW


# ==========================================
# 5. Dynamic Capability Exposure
# ==========================================


def test_capability_registry_exposes_windows():
    """CapabilityRegistry reports windows capability state dynamically."""
    cap_reg = CapabilityRegistry()
    caps = cap_reg.get_capabilities()
    assert "windows" in caps
    win_cap = caps["windows"]
    assert win_cap.name == "windows"
    assert win_cap.state in (CapabilityState.AVAILABLE, CapabilityState.UNAVAILABLE)


# ==========================================
# 6. REST API Endpoints (/system/windows)
# ==========================================


def test_api_windows_endpoints():
    """GET and POST /system/windows work with authentication."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    mock_win = WindowInfo(
        hwnd=400,
        title="Settings",
        process_id=4000,
        process_name="systemsettings.exe",
    )

    with (
        patch("mj.api.routes.system._windows_service.list_windows", new_callable=AsyncMock) as mock_list,
        patch("mj.api.routes.system._windows_service.execute_action", new_callable=AsyncMock) as mock_exec,
        TestClient(app, headers={"X-MJ-Token": token}) as client,
    ):
        mock_list.return_value = [mock_win]
        from mj.tools.system.windows.models import WindowOperationsResultData

        mock_exec.return_value = WindowOperationsResultData(
            action="minimize",
            target="Settings",
            window=mock_win,
            status="COMPLETED",
            verified=True,
            message="Minimized successfully",
        )

        # GET /system/windows
        res_get = client.get("/system/windows")
        assert res_get.status_code == 200
        data_get = res_get.json()
        assert len(data_get) == 1
        assert data_get[0]["title"] == "Settings"

        # POST /system/windows
        res_post = client.post(
            "/system/windows",
            json={"action": "minimize", "target": "Settings"},
        )
        assert res_post.status_code == 200
        data_post = res_post.json()
        assert data_post["action"] == "minimize"
        assert data_post["verified"] is True
