"""Data models and schemas for Windows Window Management (Phase 2.11)."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class WindowAction(str, Enum):
    """Supported window management operations."""

    LIST = "list"
    ACTIVE = "active"
    FIND = "find"
    FOCUS = "focus"
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    RESTORE = "restore"
    CLOSE = "close"
    MOVE = "move"
    RESIZE = "resize"
    SNAP = "snap"


class SnapDirection(str, Enum):
    """Supported window tiling / snap screen positions."""

    LEFT = "left"
    RIGHT = "right"
    TOP = "top"
    BOTTOM = "bottom"
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"


class WindowState(str, Enum):
    """Normalized lifecycle state of a desktop window."""

    NORMAL = "NORMAL"
    MINIMIZED = "MINIMIZED"
    MAXIMIZED = "MAXIMIZED"
    CLOSED = "CLOSED"
    UNKNOWN = "UNKNOWN"


class WindowRect(BaseModel):
    """Window coordinate boundary rectangle on Windows desktop."""

    left: int = Field(..., description="X coordinate of left edge")
    top: int = Field(..., description="Y coordinate of top edge")
    right: int = Field(..., description="X coordinate of right edge")
    bottom: int = Field(..., description="Y coordinate of bottom edge")
    width: int = Field(..., description="Width of window in pixels")
    height: int = Field(..., description="Height of window in pixels")


class WindowInfo(BaseModel):
    """Detailed metadata representing a single desktop window."""

    window_id: str = Field(default="", description="Unique identifier for window instance")
    handle: int = Field(default=0, description="Native Win32 window handle identifier (HWND)")
    hwnd: int = Field(default=0, description="Native Win32 window handle (backward-compatible alias)")
    title: str = Field(default="", description="Window title bar caption text")
    process_id: int = Field(default=0, description="Process ID owning this window")
    process_name: str = Field(default="", description="Executable name of owning process")
    application_id: str | None = Field(default=None, description="Application ID if correlated")
    application_name: str = Field(default="", description="Friendly application name")
    state: WindowState = Field(default=WindowState.NORMAL, description="Current normalized window state")
    is_active: bool = Field(default=False, description="Whether window currently has active keyboard focus")
    is_foreground: bool = Field(default=False, description="Alias for is_active")
    visible: bool = Field(default=True, description="Whether window is visible on desktop")
    is_visible: bool = Field(default=True, description="Alias for visible")
    is_minimized: bool = Field(default=False, description="Whether window is minimized/iconic")
    is_maximized: bool = Field(default=False, description="Whether window is maximized/zoomed")
    enabled: bool = Field(default=True, description="Whether window is enabled for user interaction")
    class_name: str | None = Field(default=None, description="Win32 window class name")
    rect: WindowRect | None = Field(default=None, description="Current pixel coordinates bounding box")
    x: int | None = Field(default=None, description="Left coordinate")
    y: int | None = Field(default=None, description="Top coordinate")
    width: int | None = Field(default=None, description="Width in pixels")
    height: int | None = Field(default=None, description="Height in pixels")
    monitor: int | None = Field(default=None, description="Monitor index if available")

    @model_validator(mode="before")
    @classmethod
    def sync_window_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        # Synchronize handle / hwnd
        h = data.get("handle") or data.get("hwnd") or 0
        data["handle"] = int(h)
        data["hwnd"] = int(h)

        if not data.get("window_id"):
            data["window_id"] = f"win_{h}"

        # Synchronize is_active / is_foreground
        is_act = bool(data.get("is_active", False) or data.get("is_foreground", False))
        data["is_active"] = is_act
        data["is_foreground"] = is_act

        # Synchronize visible / is_visible
        vis = bool(data.get("visible", True) if "visible" in data else data.get("is_visible", True))
        data["visible"] = vis
        data["is_visible"] = vis

        # Synchronize state
        is_min = bool(data.get("is_minimized", False))
        is_max = bool(data.get("is_maximized", False))
        if "state" not in data or not data["state"]:
            if is_min:
                data["state"] = WindowState.MINIMIZED
            elif is_max:
                data["state"] = WindowState.MAXIMIZED
            else:
                data["state"] = WindowState.NORMAL
        elif isinstance(data["state"], str):
            state_upper = data["state"].upper()
            if state_upper in WindowState.__members__:
                data["state"] = WindowState[state_upper]

        # Synchronize application_name
        if not data.get("application_name") and data.get("process_name"):
            proc = str(data["process_name"]).lower().replace(".exe", "").strip()
            data["application_name"] = proc.capitalize()

        # Synchronize coordinates from rect if provided
        if data.get("rect"):
            r = data["rect"]
            if isinstance(r, dict):
                data.setdefault("x", r.get("left"))
                data.setdefault("y", r.get("top"))
                data.setdefault("width", r.get("width"))
                data.setdefault("height", r.get("height"))
            elif hasattr(r, "left"):
                data.setdefault("x", r.left)
                data.setdefault("y", r.top)
                data.setdefault("width", r.width)
                data.setdefault("height", r.height)

        return data


class WindowControlResultData(BaseModel):
    """Structured response payload returned by system.window_control."""

    action: str = Field(..., description="Window operation performed")
    target: str | int | None = Field(default=None, description="Requested window search query or handle")
    window: WindowInfo | None = Field(default=None, description="Target window operated upon")
    previous_state: str | None = Field(default=None, description="Window state before operation")
    current_state: str | None = Field(default=None, description="Window state after operation")
    matched_windows: list[WindowInfo] = Field(default_factory=list, description="All candidate windows inspected")
    status: str = Field(default="COMPLETED", description="Execution status: 'COMPLETED' or 'FAILED'")
    verified: bool = Field(default=True, description="Whether window state transition was verified on OS host")
    message: str = Field(default="", description="Human-readable result summary")
    error_code: str | None = Field(default=None, description="Structured error code if failed")


# Backward-compatible alias
WindowOperationsResultData = WindowControlResultData


class WindowControlArgs(BaseModel):
    """Schema for system.window_control tool arguments."""

    action: WindowAction = Field(
        default=WindowAction.FOCUS,
        description="Operation: 'list', 'active', 'find', 'focus', 'minimize', 'maximize', 'restore', 'close', 'move', 'resize', 'snap'",
    )
    target: str | int | None = Field(
        default=None,
        description="Target window name, title keyword, executable name, or HWND handle",
    )
    title: str | None = Field(default=None, description="Explicit window title query filter")
    hwnd: int | None = Field(default=None, description="Explicit native HWND handle")
    handle: int | None = Field(default=None, description="Explicit native handle alias")
    process_name: str | None = Field(default=None, description="Process executable filter (e.g. 'notepad.exe')")
    application_name: str | None = Field(default=None, description="Application name filter (e.g. 'Notepad')")
    visible_only: bool = Field(default=True, description="Whether to filter enumeration to visible windows only")
    x: int | None = Field(default=None, description="Target X coordinate for 'move'")
    y: int | None = Field(default=None, description="Target Y coordinate for 'move'")
    width: int | None = Field(default=None, ge=50, le=7680, description="Target width in pixels for 'resize'")
    height: int | None = Field(default=None, ge=50, le=4320, description="Target height in pixels for 'resize'")
    snap_direction: SnapDirection | None = Field(
        default=None,
        description="Snap position: 'left', 'right', 'top', 'bottom', 'top_left', 'top_right', 'bottom_left', 'bottom_right'",
    )
    force: bool = Field(default=False, description="Whether to force close application without prompt")

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        raw_action = data.get("action", "focus")
        if hasattr(raw_action, "value"):
            raw_action = raw_action.value
        raw_action = str(raw_action).strip().lower()

        alias_map = {
            "list": WindowAction.LIST,
            "show_all": WindowAction.LIST,
            "show_windows": WindowAction.LIST,
            "list_windows": WindowAction.LIST,
            "enumerate": WindowAction.LIST,
            "active": WindowAction.ACTIVE,
            "active_window": WindowAction.ACTIVE,
            "get_active": WindowAction.ACTIVE,
            "current": WindowAction.ACTIVE,
            "foreground": WindowAction.ACTIVE,
            "find": WindowAction.FIND,
            "search": WindowAction.FIND,
            "locate": WindowAction.FIND,
            "dhundho": WindowAction.FIND,
            "focus": WindowAction.FOCUS,
            "activate": WindowAction.FOCUS,
            "switch": WindowAction.FOCUS,
            "bring_to_front": WindowAction.FOCUS,
            "front": WindowAction.FOCUS,
            "minimize": WindowAction.MINIMIZE,
            "min": WindowAction.MINIMIZE,
            "hide": WindowAction.MINIMIZE,
            "chhota": WindowAction.MINIMIZE,
            "maximize": WindowAction.MAXIMIZE,
            "max": WindowAction.MAXIMIZE,
            "bada": WindowAction.MAXIMIZE,
            "restore": WindowAction.RESTORE,
            "normal": WindowAction.RESTORE,
            "unmaximize": WindowAction.RESTORE,
            "close": WindowAction.CLOSE,
            "quit": WindowAction.CLOSE,
            "exit": WindowAction.CLOSE,
            "band": WindowAction.CLOSE,
            "move": WindowAction.MOVE,
            "relocate": WindowAction.MOVE,
            "resize": WindowAction.RESIZE,
            "scale": WindowAction.RESIZE,
            "snap": WindowAction.SNAP,
            "tile": WindowAction.SNAP,
        }

        if raw_action not in alias_map:
            raise ValueError(
                f"Invalid window action '{raw_action}'. Allowed actions: 'list', 'active', 'find', 'focus', 'minimize', 'maximize', 'restore', 'close', 'move', 'resize', 'snap'."
            )
        data["action"] = alias_map[raw_action].value

        # Normalize target / window_target / query aliases
        if "target" not in data or data["target"] is None:
            if "window_target" in data and data["window_target"] is not None:
                data["target"] = data["window_target"]
            elif "window_name" in data and data["window_name"] is not None:
                data["target"] = data["window_name"]
            elif "executable_name" in data and data["executable_name"] is not None:
                data["target"] = data["executable_name"]
            elif "executable" in data and data["executable"] is not None:
                data["target"] = data["executable"]
            elif "process_name" in data and data["process_name"] is not None:
                data["target"] = data["process_name"]
            elif "process" in data and data["process"] is not None:
                data["target"] = data["process"]
            elif "application_name" in data and data["application_name"] is not None:
                data["target"] = data["application_name"]
            elif "app_name" in data and data["app_name"] is not None:
                data["target"] = data["app_name"]
            elif "application" in data and data["application"] is not None:
                data["target"] = data["application"]
            elif "name" in data and data["name"] is not None:
                data["target"] = data["name"]
            elif "query" in data and data["query"] is not None:
                data["target"] = data["query"]
            elif "q" in data and data["q"] is not None:
                data["target"] = data["q"]

        # Normalize process_name aliases
        if "process_name" not in data or data["process_name"] is None:
            if "executable_name" in data and data["executable_name"] is not None:
                data["process_name"] = data["executable_name"]
            elif "executable" in data and data["executable"] is not None:
                data["process_name"] = data["executable"]

        # Handle explicit handle / hwnd
        h_val = data.get("handle") or data.get("hwnd")
        if h_val is not None:
            data["hwnd"] = int(h_val)
            data["handle"] = int(h_val)

        # If target looks like integer string, convert to int handle
        if isinstance(data.get("target"), str) and data["target"].isdigit():
            int_val = int(data["target"])
            data["hwnd"] = int_val
            data["handle"] = int_val

        # Normalize snap direction
        raw_snap = data.get("snap_direction") or data.get("direction")
        if raw_snap:
            snap_str = str(raw_snap).strip().lower().replace("-", "_").replace(" ", "_")
            snap_alias = {
                "left": SnapDirection.LEFT,
                "left_half": SnapDirection.LEFT,
                "right": SnapDirection.RIGHT,
                "right_half": SnapDirection.RIGHT,
                "top": SnapDirection.TOP,
                "top_half": SnapDirection.TOP,
                "up": SnapDirection.TOP,
                "bottom": SnapDirection.BOTTOM,
                "bottom_half": SnapDirection.BOTTOM,
                "down": SnapDirection.BOTTOM,
                "top_left": SnapDirection.TOP_LEFT,
                "top_right": SnapDirection.TOP_RIGHT,
                "bottom_left": SnapDirection.BOTTOM_LEFT,
                "bottom_right": SnapDirection.BOTTOM_RIGHT,
            }
            if snap_str in snap_alias:
                data["snap_direction"] = snap_alias[snap_str].value
            else:
                raise ValueError(f"Invalid snap direction '{raw_snap}'.")

        return data


# Backward-compatible alias
WindowOperationsArgs = WindowControlArgs
