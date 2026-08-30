"""Comprehensive Unit Test Suite for Phase 2.11 Windows Window Control."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from mj.agent.controller import AgentController
from mj.core.config import Settings
from mj.domain.enums import RiskLevel
from mj.execution.errors import (
    PermissionDeniedExecutionError,
    ToolArgumentInvalidError,
    ToolExecutionFailedError,
)
from mj.execution.models import ExecutionContext
from mj.main import create_app
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.window_control import (
    ActiveWindowTool,
    CloseWindowTool,
    FindWindowTool,
    FocusWindowTool,
    ListWindowsTool,
    MaximizeWindowTool,
    MinimizeWindowTool,
    RestoreWindowTool,
    SnapWindowTool,
    WindowControlTool,
    WindowOperationsTool,
)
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
    WindowControlArgs,
    WindowControlResultData,
    WindowInfo,
    WindowOperationsArgs,
    WindowRect,
    WindowState,
)
from mj.tools.system.windows.provider import (
    FakeWindowProvider,
    PROTECTED_SYSTEM_PROCESSES,
    WindowsWindowProvider,
)
from mj.tools.system.windows.service import WindowsWindowService
from mj.tools.system.windows.verifier import WindowsWindowVerifier
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import WindowVerificationStrategy


# ==========================================
# 1. Models & Enums Tests
# ==========================================


def test_window_action_enum_values():
    """Verify all required WindowAction enum values exist."""
    assert WindowAction.LIST.value == "list"
    assert WindowAction.ACTIVE.value == "active"
    assert WindowAction.FIND.value == "find"
    assert WindowAction.FOCUS.value == "focus"
    assert WindowAction.MINIMIZE.value == "minimize"
    assert WindowAction.MAXIMIZE.value == "maximize"
    assert WindowAction.RESTORE.value == "restore"
    assert WindowAction.CLOSE.value == "close"
    assert WindowAction.MOVE.value == "move"
    assert WindowAction.RESIZE.value == "resize"
    assert WindowAction.SNAP.value == "snap"


def test_window_state_enum_values():
    """Verify WindowState enum values."""
    assert WindowState.NORMAL.value == "NORMAL"
    assert WindowState.MINIMIZED.value == "MINIMIZED"
    assert WindowState.MAXIMIZED.value == "MAXIMIZED"
    assert WindowState.CLOSED.value == "CLOSED"
    assert WindowState.UNKNOWN.value == "UNKNOWN"



def test_window_info_model_and_sync_validators():
    """Verify WindowInfo creation, defaults, and auto-sync validators."""
    win = WindowInfo(
        hwnd=5555,
        title="Test Window",
        process_id=1234,
        process_name="test.exe",
        state=WindowState.NORMAL,
        rect=WindowRect(left=10, top=20, right=510, bottom=420, width=500, height=400),
    )
    assert win.handle == 5555
    assert win.window_id == "win_5555"
    assert win.x == 10
    assert win.y == 20
    assert win.width == 500
    assert win.height == 400
    assert win.is_minimized is False
    assert win.is_maximized is False
    assert win.is_visible is True


def test_window_info_minimized_sync():
    """Verify WindowInfo state sync when marked minimized."""
    win = WindowInfo(
        hwnd=6666,
        title="Minimized Window",
        is_minimized=True,
    )
    assert win.state == WindowState.MINIMIZED


def test_window_info_maximized_sync():
    """Verify WindowInfo state sync when marked maximized."""
    win = WindowInfo(
        hwnd=7777,
        title="Maximized Window",
        is_maximized=True,
    )
    assert win.state == WindowState.MAXIMIZED


def test_window_control_args_normalization():
    """Verify WindowControlArgs aliases, action normalization, and handle coercion."""
    args = WindowControlArgs(action="activate", window_target="Notepad")
    assert args.action == WindowAction.FOCUS
    assert args.target == "Notepad"

    args_hwnd = WindowControlArgs(action="focus", target="8888")
    assert args_hwnd.hwnd == 8888
    assert args_hwnd.handle == 8888

    args_snap = WindowControlArgs(action="tile", target="Chrome", direction="left_half")
    assert args_snap.action == WindowAction.SNAP
    assert args_snap.snap_direction == SnapDirection.LEFT


def test_window_control_args_invalid_action():
    """Verify invalid action raises validation error."""
    with pytest.raises(ValueError, match="Invalid window action"):
        WindowControlArgs(action="destroy_everything", target="test")


def test_window_control_result_data_serialization():
    """Verify WindowControlResultData serializes and maintains required fields."""
    res = WindowControlResultData(
        action="focus",
        target="Notepad",
        current_state="normal",
        status="COMPLETED",
        verified=True,
        message="Window focused",
    )
    data = res.model_dump()
    assert data["action"] == "focus"
    assert data["target"] == "Notepad"
    assert data["status"] == "COMPLETED"
    assert data["verified"] is True


# ==========================================
# 2. Provider Tests (Windows & Fake)
# ==========================================


def test_fake_window_provider_list_and_active():
    """Verify FakeWindowProvider lists windows and returns active foreground window."""
    provider = FakeWindowProvider()
    windows = provider.list_windows(visible_only=True)
    assert len(windows) >= 3
    active = provider.get_active_window()
    assert active is not None
    assert active.hwnd == 1001
    assert "Notepad" in active.title


def test_fake_window_provider_find_and_ranking():
    """Verify deterministic ranking in FakeWindowProvider."""
    provider = FakeWindowProvider()

    # Exact match
    win, _ = provider.find_window(target="Untitled - Notepad")
    assert win.hwnd == 1001

    # App name match
    win_app, _ = provider.find_window(application_name="Chrome")
    assert win_app.hwnd == 1002

    # Process match
    win_proc, _ = provider.find_window(process_name="code.exe")
    assert win_proc.hwnd == 1003


def test_fake_window_provider_state_mutations():
    """Verify focus, minimize, maximize, restore, close, move, resize on FakeWindowProvider."""
    provider = FakeWindowProvider()

    # Minimize
    assert provider.minimize(1001) is True
    w = next(w for w in provider.list_windows() if w.hwnd == 1001)
    assert w.is_minimized is True
    assert w.state == WindowState.MINIMIZED

    # Maximize
    assert provider.maximize(1001) is True
    w = next(w for w in provider.list_windows() if w.hwnd == 1001)
    assert w.is_maximized is True
    assert w.state == WindowState.MAXIMIZED

    # Restore
    assert provider.restore(1001) is True
    w = next(w for w in provider.list_windows() if w.hwnd == 1001)
    assert w.is_maximized is False
    assert w.is_minimized is False

    # Move & Resize
    assert provider.move(1001, 200, 300) is True
    assert provider.resize(1001, 600, 500) is True
    w = next(w for w in provider.list_windows() if w.hwnd == 1001)
    assert w.width == 600
    assert w.height == 500

    # Close
    assert provider.close(1001) is True
    assert provider.validate_handle(1001) is False


def test_windows_provider_ranking_exact_app_process():
    """Verify match ranking order in WindowsWindowProvider."""
    provider = WindowsWindowProvider()
    mock_windows = [
        WindowInfo(hwnd=101, title="Untitled - Notepad", process_id=1001, process_name="notepad.exe", application_name="Notepad"),
        WindowInfo(hwnd=102, title="Google Chrome", process_id=1002, process_name="chrome.exe", application_name="Chrome"),
        WindowInfo(hwnd=103, title="Visual Studio Code", process_id=1003, process_name="code.exe", application_name="Code"),
    ]

    with patch.object(provider, "list_windows", return_value=mock_windows), patch.object(provider, "_user32") as mock_u32:
        mock_u32.IsWindow.return_value = True

        # Tier 1 Exact title
        win, _ = provider.find_window(target="Google Chrome")
        assert win.hwnd == 102

        # Tier 2 Exact app name
        win_app, _ = provider.find_window(target="Notepad")
        assert win_app.hwnd == 101

        # Tier 3 Process name
        win_proc, _ = provider.find_window(target="code")
        assert win_proc.hwnd == 103


def test_windows_provider_ambiguity_raises_error():
    """Ambiguous matches across different applications raise AmbiguousWindowTargetError."""
    provider = WindowsWindowProvider()
    mock_windows = [
        WindowInfo(hwnd=201, title="Project - Editor A", process_id=2001, process_name="editor1.exe", application_name="EditorA"),
        WindowInfo(hwnd=202, title="Project - Editor B", process_id=2002, process_name="editor2.exe", application_name="EditorB"),
    ]

    with patch.object(provider, "list_windows", return_value=mock_windows), patch.object(provider, "_user32") as mock_u32:
        mock_u32.IsWindow.return_value = True
        with pytest.raises(AmbiguousWindowTargetError) as exc_info:
            provider.find_window(target="Project")
        assert "Multiple windows matched" in str(exc_info.value)


def test_windows_provider_protected_processes():
    """Closing critical system process is forbidden with WindowAccessDeniedError."""
    provider = WindowsWindowProvider()
    for proc in PROTECTED_SYSTEM_PROCESSES:
        win = WindowInfo(hwnd=99, title="System Win", process_id=4, process_name=proc)
        with patch.object(provider, "get_window_info", return_value=win), patch.object(provider, "_user32") as mock_u32:
            mock_u32.IsWindow.return_value = True
            with pytest.raises(WindowAccessDeniedError):
                provider.close(hwnd=99)


def test_windows_provider_validate_handle():
    """Verify handle validation against expected PID and process name."""
    provider = WindowsWindowProvider()
    with patch.object(provider, "_user32") as mock_u32, patch.object(provider, "_get_process_name_by_pid", return_value="notepad.exe"):
        mock_u32.IsWindow.return_value = True
        # Match
        assert provider.validate_handle(hwnd=100, expected_process_name="notepad") is True
        # Mismatch
        assert provider.validate_handle(hwnd=100, expected_process_name="chrome") is False


# ==========================================
# 3. Verifier & Service Tests
# ==========================================


@pytest.mark.asyncio
async def test_window_verifier_with_fake_provider():
    """Verify WindowsWindowVerifier handles states using FakeWindowProvider."""
    provider = FakeWindowProvider()
    verifier = WindowsWindowVerifier(provider)

    # Focus verification
    v_f, st_f, _ = await verifier.verify_action(WindowAction.FOCUS, hwnd=1001)
    assert v_f is True
    assert st_f == "FOCUSED"

    # Close verification
    provider.close(1001)
    v_c, st_c, _ = await verifier.verify_action(WindowAction.CLOSE, hwnd=1001)
    assert v_c is True
    assert st_c == "CLOSED"


@pytest.mark.asyncio
async def test_window_service_list_and_active_actions():
    """WindowService handles LIST and ACTIVE actions properly."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)

    # LIST action
    res_list = await service.execute_action(action=WindowAction.LIST)
    assert res_list.status == "COMPLETED"
    assert res_list.current_state == "LISTED"
    assert len(res_list.matched_windows) >= 3

    # ACTIVE action
    res_act = await service.execute_action(action=WindowAction.ACTIVE)
    assert res_act.status == "COMPLETED"
    assert res_act.window is not None
    assert res_act.window.hwnd == 1001


@pytest.mark.asyncio
async def test_window_service_dry_run_no_mutation():
    """Dry run returns simulated outcome without changing window state."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)

    res = await service.execute_action(action=WindowAction.MINIMIZE, target="Notepad", dry_run=True)
    assert res.status == "COMPLETED"
    assert "Dry run" in res.message
    win = provider.get_active_window()
    assert win.is_minimized is False


@pytest.mark.asyncio
async def test_window_service_timeout_handling():
    """WindowService raises WindowOperationTimeoutError when execution exceeds timeout."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)

    with patch.object(service, "_execute_internal", side_effect=asyncio.TimeoutError):
        with pytest.raises(WindowOperationTimeoutError):
            await service.execute_action(action="focus", target="Notepad", timeout_seconds=0.01)


# ==========================================
# 4. Tool Classes & ToolRegistry Tests
# ==========================================


@pytest.mark.asyncio
async def test_window_control_tool_execution_success():
    """WindowControlTool executes actions and returns structured dictionary."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)
    tool = WindowControlTool(service=service)

    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")
    res = await tool.execute(ctx, {"action": "minimize", "target": "Notepad"})

    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert res["action"] == "minimize"


@pytest.mark.asyncio
async def test_window_control_tool_argument_invalid():
    """WindowControlTool maps target not found to ToolArgumentInvalidError."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)
    tool = WindowControlTool(service=service)

    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")
    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"action": "focus", "target": "NonExistentAppWindow_9999"})


@pytest.mark.asyncio
async def test_window_control_tool_permission_denied():
    """WindowControlTool maps protected process closing to PermissionDeniedExecutionError."""
    provider = FakeWindowProvider()
    # Add protected process window
    provider._windows[999] = WindowInfo(hwnd=999, title="Explorer", process_id=4, process_name="explorer.exe")
    service = WindowsWindowService(provider)
    tool = WindowControlTool(service=service)

    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")
    with pytest.raises(PermissionDeniedExecutionError):
        await tool.execute(ctx, {"action": "close", "hwnd": 999})


@pytest.mark.asyncio
async def test_convenience_window_tools():
    """Verify ListWindowsTool, ActiveWindowTool, FindWindowTool, CloseWindowTool convenience wrappers."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)
    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")

    # ListWindowsTool
    list_tool = ListWindowsTool(service=service)
    res_l = await list_tool.execute(ctx, {})
    assert res_l["action"] == "list"

    # ActiveWindowTool
    act_tool = ActiveWindowTool(service=service)
    res_a = await act_tool.execute(ctx, {})
    assert res_a["action"] == "active"

    # FindWindowTool
    find_tool = FindWindowTool(service=service)
    res_f = await find_tool.execute(ctx, {"target": "Chrome"})
    assert res_f["action"] == "find"
    assert res_f["window"]["hwnd"] == 1002

    # CloseWindowTool
    close_tool = CloseWindowTool(service=service)
    res_c = await close_tool.execute(ctx, {"target": "Notepad"})
    assert res_c["action"] == "close"


def test_tool_registry_and_risk_policies():
    """Verify all window tools registered in default registry and risk policies."""
    reg = get_default_tool_registry()

    assert reg.has("system.window_control")
    assert reg.has("system.list_windows")
    assert reg.has("system.active_window")
    assert reg.has("system.find_window")
    assert reg.has("system.focus_window")
    assert reg.has("system.minimize_window")
    assert reg.has("system.maximize_window")
    assert reg.has("system.restore_window")
    assert reg.has("system.close_window")
    assert reg.has("system.snap_window")

    # Check risk policies
    assert DEFAULT_TOOL_POLICIES["system.window_control"].risk_level == RiskLevel.LOW
    assert DEFAULT_TOOL_POLICIES["system.list_windows"].risk_level == RiskLevel.LOW
    assert DEFAULT_TOOL_POLICIES["system.active_window"].risk_level == RiskLevel.LOW
    assert DEFAULT_TOOL_POLICIES["system.find_window"].risk_level == RiskLevel.LOW
    assert DEFAULT_TOOL_POLICIES["system.close_window"].risk_level == RiskLevel.MEDIUM


# ==========================================
# 5. Verification Strategy Tests
# ==========================================


@pytest.mark.asyncio
async def test_window_verification_strategy():
    """WindowVerificationStrategy verifies window execution results."""
    strat = WindowVerificationStrategy()
    assert strat.supports("system.window_control")
    assert strat.supports("system.list_windows")
    assert strat.supports("system.focus_window")
    assert strat.supports("system.close_window")

    from mj.domain.tool import ToolCall, ToolResult
    from mj.verification.observer import SystemObserver

    call = ToolCall(call_id="c1", tool_name="system.window_control", arguments={"action": "focus", "target": "Notepad"})
    res = ToolResult(
        call_id="c1",
        tool_name="system.window_control",
        success=True,
        data={"action": "focus", "status": "COMPLETED", "verified": True, "current_state": "normal"},
    )
    observer = SystemObserver()

    v_res = await strat.verify(call, res, observer)
    assert v_res.status.value == "VERIFIED"
    assert v_res.verified is True



def test_verification_registry_contains_window_strategy():
    """VerificationRegistry includes WindowVerificationStrategy with top priority."""
    v_reg = get_default_verification_registry()
    strat = v_reg.get_strategy_for_tool("system.window_control")
    assert isinstance(strat, WindowVerificationStrategy)


# ==========================================
# 6. Adapter Tests (FakeSystemAdapter)
# ==========================================


@pytest.mark.asyncio
async def test_fake_system_adapter_window_control():
    """FakeSystemAdapter window_control mock execution."""
    adapter = FakeSystemAdapter()
    res = await adapter.window_control(action="minimize", target="Notepad")
    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["action"] == "minimize"


# ==========================================
# 7. REST API Endpoints Tests
# ==========================================


def test_api_windows_active_and_control_endpoints():
    """Test /system/windows/active and /system/windows/control API endpoints."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)
    token = app.state.token_manager.token

    mock_win = WindowInfo(
        hwnd=500,
        title="Active Notepad",
        process_id=5000,
        process_name="notepad.exe",
    )

    with (
        patch("mj.api.routes.system._windows_service.get_active_window", new_callable=AsyncMock) as mock_act,
        patch("mj.api.routes.system._windows_service.execute_action", new_callable=AsyncMock) as mock_exec,
        TestClient(app, headers={"X-MJ-Token": token}) as client,
    ):
        mock_act.return_value = mock_win
        mock_exec.return_value = WindowControlResultData(
            action="minimize",
            target="Notepad",
            window=mock_win,
            status="COMPLETED",
            verified=True,
            message="Minimized successfully",
        )

        # GET /system/windows/active
        res_act = client.get("/system/windows/active")
        assert res_act.status_code == 200
        assert res_act.json()["title"] == "Active Notepad"

        # POST /system/windows/control
        res_ctrl = client.post("/system/windows/control", json={"action": "minimize", "target": "Notepad"})
        assert res_ctrl.status_code == 200
        assert res_ctrl.json()["status"] == "COMPLETED"
        assert res_ctrl.json()["verified"] is True


# ==========================================
# 8. Agent Controller Intent Routing Tests
# ==========================================


def test_agent_controller_window_intent_resolution():
    """AgentController correctly routes window management natural language queries."""
    controller = AgentController()
    route_mock = MagicMock()
    route_mock.target_capability = None

    # Focus / Bring to front
    t1, a1 = controller._resolve_tool_and_args(route_mock, None, "notepad samne lao")
    assert t1 == "system.window_control"
    assert a1["action"] == "focus"
    assert a1["target"] == "notepad"

    # Minimize
    t2, a2 = controller._resolve_tool_and_args(route_mock, None, "chrome minimize karo")
    assert t2 == "system.window_control"
    assert a2["action"] == "minimize"
    assert a2["target"] == "chrome"

    # Maximize
    t3, a3 = controller._resolve_tool_and_args(route_mock, None, "code window maximize kar do")
    assert t3 == "system.window_control"
    assert a3["action"] == "maximize"

    # List windows
    t4, a4 = controller._resolve_tool_and_args(route_mock, None, "list all active windows")
    assert t4 == "system.window_control"
    assert a4["action"] == "list"

    # Active window
    t5, a5 = controller._resolve_tool_and_args(route_mock, None, "kaunsi window active hai")
    assert t5 == "system.window_control"
    assert a5["action"] == "active"


# ==========================================
# 9. Additional Corner Case & Geometry Tests
# ==========================================


def test_snap_direction_enum_all_values():
    """Verify all 8 snap directions exist."""
    assert SnapDirection.LEFT.value == "left"
    assert SnapDirection.RIGHT.value == "right"
    assert SnapDirection.TOP.value == "top"
    assert SnapDirection.BOTTOM.value == "bottom"
    assert SnapDirection.TOP_LEFT.value == "top_left"
    assert SnapDirection.TOP_RIGHT.value == "top_right"
    assert SnapDirection.BOTTOM_LEFT.value == "bottom_left"
    assert SnapDirection.BOTTOM_RIGHT.value == "bottom_right"


def test_fake_provider_find_by_hwnd():
    """Direct HWND lookup in FakeWindowProvider."""
    provider = FakeWindowProvider()
    win, matched = provider.find_window(hwnd=1002)
    assert win.hwnd == 1002
    assert win.process_name == "chrome.exe"
    assert len(matched) == 1

    with pytest.raises(WindowNotFoundError):
        provider.find_window(hwnd=999999)


def test_fake_provider_empty_target_raises():
    """Empty query target in find_window raises WindowNotFoundError."""
    provider = FakeWindowProvider()
    with pytest.raises(WindowNotFoundError):
        provider.find_window(target="")


def test_fake_provider_resize_min_dimensions():
    """Resizing window below minimum 50x50 raises InvalidWindowCoordinatesError."""
    provider = FakeWindowProvider()
    with pytest.raises(InvalidWindowCoordinatesError):
        provider.resize(1001, width=30, height=30)


def test_fake_provider_snap_all_directions():
    """Verify all snap directions execute without errors."""
    provider = FakeWindowProvider()
    for direction in SnapDirection:
        assert provider.snap(1001, direction) is True


@pytest.mark.asyncio
async def test_window_service_move_action():
    """WindowService executes MOVE action and returns expected coords."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)

    res = await service.execute_action(action=WindowAction.MOVE, target="Notepad", x=150, y=250)
    assert res.status == "COMPLETED"
    assert res.action == "move"
    assert res.window.x == 150
    assert res.window.y == 250


@pytest.mark.asyncio
async def test_window_service_resize_action():
    """WindowService executes RESIZE action and returns updated dimensions."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)

    res = await service.execute_action(action=WindowAction.RESIZE, target="Notepad", width=950, height=650)
    assert res.status == "COMPLETED"
    assert res.action == "resize"
    assert res.window.width == 950
    assert res.window.height == 650


@pytest.mark.asyncio
async def test_window_control_tool_dry_run():
    """WindowControlTool with dry_run=True returns non-destructive plan."""
    provider = FakeWindowProvider()
    service = WindowsWindowService(provider)
    tool = WindowControlTool(service=service)

    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")
    res = await tool.execute(ctx, {"action": "close", "target": "Chrome"}, dry_run=True)
    assert res["status"] == "COMPLETED"
    assert "Dry run" in res["message"]
    # Verify Chrome still exists
    assert provider.validate_handle(1002) is True

