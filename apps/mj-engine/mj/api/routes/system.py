from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from mj.confirmation.http_gate import (
    ConfirmationUnavailableError,
    PendingConfirmation,
    raise_confirmation,
    step_target,
)
from mj.core.logging import get_logger
from mj.persistence.database import get_db_session
from mj.security.auth import require_auth
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
)
from mj.security.policies import SecurityPolicyEvaluator
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.audio.errors import (
    AudioDeviceUnavailableError,
    AudioError,
    VolumeValueInvalidError,
)
from mj.tools.system.audio.models import (
    VolumeAction,
    VolumeControlArgs,
    VolumeControlResultData,
    VolumeState,
)
from mj.tools.system.audio.service import AudioVolumeService
from mj.tools.system.display.errors import (
    BrightnessDeviceUnavailableError,
    BrightnessNotSupportedError,
    BrightnessValueInvalidError,
    DisplayBrightnessError,
)
from mj.tools.system.display.models import (
    BrightnessAction,
    BrightnessControlArgs,
    BrightnessControlResultData,
    BrightnessState,
)
from mj.tools.system.display.service import DisplayBrightnessService
from mj.tools.system.models import SystemStatus
from mj.tools.system.overview.errors import (
    SystemOverviewError,
    SystemOverviewTimeoutError,
)
from mj.tools.system.overview.models import SystemOverviewResultData
from mj.tools.system.overview.service import SystemOverviewService
from mj.tools.system.processes.errors import (
    ProcessError,
    ProcessLimitInvalidError,
    ProcessMonitorTimeoutError,
)
from mj.tools.system.processes.models import ProcessMonitorResultData
from mj.tools.system.processes.service import ProcessMonitorService
from mj.tools.system.files.errors import (
    DestinationAlreadyExistsError,
    DestinationParentNotFoundError,
    DirectoryNotEmptyError,
    FileAccessDeniedError,
    FileOperationError,
    FileOperationTimeoutError,
    InvalidPathError,
    PathTraversalError,
    ProtectedPathError,
    SourceAndDestinationSameError,
    SourceNotFoundError,
)
from mj.tools.system.files.models import (
    FileOperationArgs,
    FileOperationResultData,
)
from mj.tools.system.files.service import FileOperationService
from mj.tools.system.search.errors import (
    InvalidSearchQueryError,
    InvalidSearchScopeError,
    SearchError,
    SearchLimitInvalidError,
    SearchScopeAccessDeniedError,
    SearchScopeNotFoundError,
)
from mj.tools.system.search.models import SearchResultPayload
from mj.tools.system.search.service import FileSearchService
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
    WindowAction,
    WindowControlArgs,
    WindowControlResultData,
    WindowInfo,
    WindowOperationsArgs,
    WindowOperationsResultData,
)
from mj.tools.system.windows.service import WindowsWindowService


router = APIRouter(prefix="/system", tags=["System"], dependencies=[Depends(require_auth)])
logger = get_logger("mj.api.system")

FILE_OPERATION_TOOL = "system.file_operations"
"""The registered tool this route's payload is. Named once: the held task, the confirmation and the policy all
have to agree on it, and an approval is bound to the tool name the policy asked about."""

# Default system adapter instance for API reporting
_system_adapter = WindowsAdapter()
_search_service = FileSearchService()
_audio_service = AudioVolumeService()
_display_service = DisplayBrightnessService()
_process_service = ProcessMonitorService()
_overview_service = SystemOverviewService()
_windows_service = WindowsWindowService()
_file_operations_service = FileOperationService()



def get_active_system_adapter() -> WindowsAdapter:
    """Return the global active WindowsAdapter instance."""
    return _system_adapter


# The tool each route's payload is, named once for the same reason `FILE_OPERATION_TOOL` is: the policy
# and the held confirmation both have to agree with the tool registry on what is being asked for. A
# mismatch is not a naming detail - `denied_tools` is matched on these strings, so a route that asked
# about the wrong one would report ALLOW for work the user has blocked.

WINDOW_CONTROL_TOOL = "system.window_control"
WINDOW_OPERATIONS_TOOL = "system.window_operations"
VOLUME_CONTROL_TOOL = "system.volume_control"
BRIGHTNESS_CONTROL_TOOL = "system.brightness_control"

_WINDOW_ACTION_TOOLS: dict[WindowAction, str] = {
    WindowAction.LIST: "system.list_windows",
    WindowAction.ACTIVE: "system.active_window",
    WindowAction.FIND: "system.find_window",
    WindowAction.FOCUS: "system.focus_window",
    WindowAction.MINIMIZE: "system.minimize_window",
    WindowAction.MAXIMIZE: "system.maximize_window",
    WindowAction.RESTORE: "system.restore_window",
    WindowAction.CLOSE: "system.close_window",
    WindowAction.SNAP: "system.snap_window",
}
"""Which registered tool actually performs each window action, rather than the umbrella tool for all of them.

`system.window_control` is LOW risk whatever it is asked to do, `system.close_window` is MEDIUM and
irreversible, and that is the distinction the whole guard turns on: a user who writes
`denied_tools={"system.close_window"}` names the close, and asked about `system.window_control` the policy
cannot see that they meant it. Every tool listed here fixes its own action (`CloseWindowTool` sets `close`
itself), so naming it can never run a different action than the one that was requested - which is the
reason `move` and `resize` are absent and fall back to the route's own tool: no registered tool fixes
those, so an approval for a move could not be trusted to perform one.
"""

_VOLUME_ACTION_TOOLS: dict[VolumeAction, str] = {
    VolumeAction.GET: "system.get_volume",
    VolumeAction.SET: "system.set_volume",
}
"""As above, for volume: `get` and `set` are tools of their own; raise, lower, mute and unmute are not."""

_BRIGHTNESS_ACTION_TOOLS: dict[BrightnessAction, str] = {
    BrightnessAction.GET: "system.get_brightness",
    BrightnessAction.SET: "system.set_brightness",
}
"""As above, for brightness. A raise or a lower has no tool that fixes its action, so it is asked about as
`system.brightness_control`, which is the tool that would really run it."""


def _tool_for_window_action(action: WindowAction, umbrella: str) -> str:
    return _WINDOW_ACTION_TOOLS.get(action, umbrella)


def _tool_for_volume_action(action: VolumeAction) -> str:
    return _VOLUME_ACTION_TOOLS.get(action, VOLUME_CONTROL_TOOL)


def _tool_for_brightness_action(action: BrightnessAction) -> str:
    return _BRIGHTNESS_ACTION_TOOLS.get(action, BRIGHTNESS_CONTROL_TOOL)


def _window_subject(payload: WindowControlArgs) -> str:
    """The thing a window action is aimed at, in the words somebody would use to ask for it.

    Read from the same fields the window service itself reads, so the question the user is shown names the
    window that would actually be affected rather than a generic "the window".
    """
    for named in (payload.target, payload.title, payload.process_name, payload.application_name, payload.hwnd):
        if named is not None and named != "":
            return f"'{named}'"
    return "the foreground"


def _describe_window_call(payload: WindowControlArgs) -> str:
    """What this call would do, in one phrase, for a title and a plain-English confirmation."""
    action = payload.action.value
    subject = _window_subject(payload)
    if action == "move":
        return f"move the {subject} window to ({payload.x}, {payload.y})"
    if action == "resize":
        return f"resize the {subject} window to {payload.width}x{payload.height}"
    return f"{action} the {subject} window"


def _describe_file_call(payload: FileOperationArgs) -> str:
    """The path an operation is aimed at, quoted the way a person quoting a filename would."""
    return f"'{payload.source}'"


def _describe_volume_call(payload: VolumeControlArgs) -> str:
    action = payload.action.value
    if payload.action is VolumeAction.SET and payload.value is not None:
        return f"set the system volume to {payload.value:g}"
    return f"{action} the system volume"


def _describe_brightness_call(payload: BrightnessControlArgs) -> str:
    action = payload.action.value
    if payload.action is BrightnessAction.SET and payload.value is not None:
        return f"set the display brightness to {payload.value:g}"
    return f"{action} the display brightness"


def _enforce_policy(
    tool_name: str,
    arguments: dict[str, Any],
    target: str | None = None,
) -> PermissionDecision:
    """Ask the security policy about one call before it is carried out, and refuse it if the policy refuses.

    Every mutating route in this module asks this first. The four that did not - window control, the
    window operations alias, volume and brightness - called their service directly, so a decision the
    policy had already made was never read: `denied_tools={"system.close_window"}` produced a DENY that
    the route never saw and the window closed anyway. A status code alone would not have shown that,
    which is why the route's own tests watch `evaluate` rather than the response.

    A DENY carries the policy's own reason through, rather than being flattened into a bare 403: the
    person who set the rule is the one who has to be able to learn that it is the reason.

    The target is the one `mj.confirmation.http_gate` and the agent loop both read out of the same
    arguments, so what the policy is asked about, what an approval is bound to and what runs are one thing.
    `target` overrides it for the file route, which asks about the source rather than the destination: the
    thing being destroyed is the source, and the destination is only where it lands.
    """
    decision = SecurityPolicyEvaluator().evaluate(
        PermissionEvaluationInput(
            tool_name=tool_name,
            target=target if target is not None else step_target(arguments),
            action_arguments=arguments,
        )
    )
    if decision.decision == PermissionDecisionType.DENY:
        raise HTTPException(
            status_code=403,
            detail=decision.reason or f"'{tool_name}' is not permitted by your security policy.",
        )
    return decision


@router.get("/status", response_model=SystemStatus, summary="Get system capability and dependency status")
async def get_system_status() -> SystemStatus:
    """Retrieve platform detection, adapter readiness, dependencies, and capability discovery map."""
    adapter = get_active_system_adapter()
    return adapter.get_status()


@router.get(
    "/files/search",
    response_model=SearchResultPayload,
    summary="Search for files and folders on local filesystem",
)
async def search_system_files(
    q: str = Query(..., min_length=1, description="Search term, filename, folder name, or pattern"),
    scope: str = Query("Downloads", description="Search scope (e.g. 'Downloads', 'Desktop', 'C:')"),
    file_type: str = Query("both", description="Object type: 'file', 'folder', or 'both'"),
    extension: str | None = Query(None, description="Optional extension filter (e.g. '.pdf')"),
    limit: int = Query(20, ge=1, le=100, description="Result limit (1 - 100)"),
) -> SearchResultPayload:
    """Execute a controlled, bounded, ranked, and verified filesystem search."""
    try:
        return await _search_service.search(
            query=q,
            scope=scope,
            file_type=file_type,
            extension=extension,
            limit=limit,
        )
    except (
        InvalidSearchQueryError,
        InvalidSearchScopeError,
        SearchScopeNotFoundError,
        SearchScopeAccessDeniedError,
        SearchLimitInvalidError,
    ) as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except SearchError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected search error: {err}") from err


@router.get(
    "/audio/volume",
    response_model=VolumeState,
    summary="Get current Windows master volume and mute state",
)
async def get_system_volume() -> VolumeState:
    """Retrieve master volume level [0 - 100] and mute status."""
    try:
        return await _audio_service.get_state()
    except AudioDeviceUnavailableError as err:
        raise HTTPException(status_code=503, detail=err.message) from err
    except AudioError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected audio error: {err}") from err


@router.post(
    "/audio/volume",
    response_model=VolumeControlResultData,
    responses={
        202: {"model": PendingConfirmation, "description": "Held until its confirmation is approved; nothing changed."},
        403: {"description": "The user's security policy refuses this call."},
        503: {"description": "The confirmation could not be recorded, so the change was not attempted."},
    },
    summary="Control Windows master audio volume level and mute state",
)
async def control_system_volume(
    payload: VolumeControlArgs,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> VolumeControlResultData:
    """Perform volume mutation (get, set, increase, decrease, mute, unmute).

    Asked of the security policy first, the way `POST /system/files/operations` is. This used to call the
    audio service directly, so the volume changed whatever the policy had decided about it - a
    `denied_tools` entry naming this tool was a DENY the route never saw, and a policy set to confirm
    medium-risk work never got the chance to ask. Nothing about the default policy changes: a read or a
    volume change is still carried out at once, and only a policy that says so holds or refuses it.
    """
    arguments = payload.model_dump(mode="json")
    tool_name = _tool_for_volume_action(payload.action)
    decision = _enforce_policy(tool_name, arguments)
    if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
        return await _hold_until_confirmed(
            db=db,
            tool_name=tool_name,
            arguments=arguments,
            decision=decision,
            action=payload.action.value,
            subject="the system volume",
            what=_describe_volume_call(payload),
        )

    try:
        return await _audio_service.execute_action(
            action=payload.action,
            value=payload.value,
        )
    except VolumeValueInvalidError as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except AudioDeviceUnavailableError as err:
        raise HTTPException(status_code=503, detail=err.message) from err
    except AudioError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected audio error: {err}") from err


@router.get(
    "/display/brightness",
    response_model=BrightnessState,
    summary="Get current Windows display brightness percentage and support status",
)
async def get_system_brightness() -> BrightnessState:
    """Retrieve primary display brightness level [0 - 100] and hardware support status."""
    try:
        return await _display_service.get_state()
    except BrightnessDeviceUnavailableError as err:
        raise HTTPException(status_code=503, detail=err.message) from err
    except DisplayBrightnessError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected display error: {err}") from err


@router.post(
    "/display/brightness",
    response_model=BrightnessControlResultData,
    responses={
        202: {"model": PendingConfirmation, "description": "Held until its confirmation is approved; nothing changed."},
        403: {"description": "The user's security policy refuses this call."},
        503: {"description": "The confirmation could not be recorded, so the change was not attempted."},
    },
    summary="Control Windows display brightness level",
)
async def control_system_brightness(
    payload: BrightnessControlArgs,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> BrightnessControlResultData:
    """Perform brightness mutation (get, set, increase, decrease).

    Asked of the security policy first, for the reason `POST /system/audio/volume` is: the display
    service used to be called directly, so a decision the policy had already made was never read and a
    blocked or hold-worthy call went through anyway.
    """
    arguments = payload.model_dump(mode="json")
    tool_name = _tool_for_brightness_action(payload.action)
    decision = _enforce_policy(tool_name, arguments)
    if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
        return await _hold_until_confirmed(
            db=db,
            tool_name=tool_name,
            arguments=arguments,
            decision=decision,
            action=payload.action.value,
            subject="the display brightness",
            what=_describe_brightness_call(payload),
        )

    try:
        return await _display_service.execute_action(
            action=payload.action,
            value=payload.value,
        )
    except BrightnessValueInvalidError as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except BrightnessNotSupportedError:
        return BrightnessControlResultData(
            action=payload.action.value if hasattr(payload.action, "value") else str(payload.action),
            brightness=None,
            supported=False,
            status="FAILED",
            verified=True,
            error_code="BRIGHTNESS_NOT_SUPPORTED",
        )
    except BrightnessDeviceUnavailableError as err:
        raise HTTPException(status_code=503, detail=err.message) from err
    except DisplayBrightnessError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected display error: {err}") from err


@router.get(
    "/processes",
    response_model=ProcessMonitorResultData,
    summary="Inspect, filter, rank, and count running system processes",
)
async def get_system_processes(
    action: str = Query("list", description="Action: 'list', 'top_cpu', 'top_memory', 'find', 'count'"),
    q: str | None = Query(None, description="Optional name/exe filter string"),
    sort_by: str = Query("cpu", description="Sort order: 'cpu', 'memory', 'name', 'pid'"),
    limit: int = Query(20, ge=1, le=100, description="Result limit (1 - 100)"),
    pid: int | None = Query(None, description="Optional PID filter"),
) -> ProcessMonitorResultData:
    """Inspect and query running system processes with resource metrics."""
    try:
        return await _process_service.execute_action(
            action=action,
            query=q,
            sort_by=sort_by,
            limit=limit,
            pid=pid,
        )
    except ProcessLimitInvalidError as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except ProcessMonitorTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except ProcessError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected process monitoring error: {err}") from err


@router.get(
    "/overview",
    response_model=SystemOverviewResultData,
    summary="Retrieve overall system resource overview, Task Manager metrics, and health",
)
async def get_system_overview_api(
    action: str = Query("overview", description="Action: 'overview', 'cpu', 'memory', 'process_count', 'health'"),
    top_process_limit: int = Query(10, ge=1, le=50, description="Top process count (1 - 50)"),
    include_processes: bool = Query(True, description="Whether to include top CPU and RAM process records"),
    include_disk: bool = Query(False, description="Whether to include primary storage drive metrics"),
) -> SystemOverviewResultData:
    """Query comprehensive system health, CPU, RAM, uptime, and Task Manager summary."""
    try:
        return await _overview_service.execute_action(
            action=action,
            top_process_limit=top_process_limit,
            include_processes=include_processes,
            include_disk=include_disk,
        )
    except SystemOverviewTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except SystemOverviewError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected system overview error: {err}") from err


@router.get(
    "/windows",
    response_model=list[WindowInfo],
    summary="List active top-level desktop windows",
)
async def list_desktop_windows(
    visible_only: bool = Query(True, description="Filter to visible top-level windows only"),
) -> list[WindowInfo]:
    """Retrieve all active desktop windows with handles, titles, and processes."""
    try:
        return await _windows_service.list_windows(visible_only=visible_only)
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Failed to list desktop windows: {err}") from err


@router.get(
    "/windows/active",
    response_model=WindowInfo | None,
    summary="Get currently active foreground desktop window",
)
async def get_active_desktop_window() -> WindowInfo | None:
    """Retrieve metadata for current foreground active window."""
    try:
        return await _windows_service.get_active_window()
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Failed to get active desktop window: {err}") from err


@router.post(
    "/windows/control",
    response_model=WindowControlResultData,
    responses={
        202: {"model": PendingConfirmation, "description": "Held until its confirmation is approved; nothing changed."},
        403: {"description": "The user's security policy refuses this call."},
        503: {"description": "The confirmation could not be recorded, so nothing was attempted."},
    },
    summary="Controlled Windows window management: list, active, find, focus, minimize, maximize, restore, close, move, resize, snap",
)
async def control_desktop_window(
    payload: WindowControlArgs,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WindowControlResultData:
    """Execute controlled window management action on host.

    Asked of the security policy first, and about the tool that would really perform the action rather
    than the umbrella one: this used to call the window service directly, so `denied_tools=
    {"system.close_window"}` produced a DENY that nobody read and the window closed anyway. A close is
    the case that matters, because it is the only window action with an irreversible side effect of its
    own.

    A move and a resize have no registered tool that fixes their action, so they are asked about under this
    route's own `system.window_control`, whose policy is the same one the agent path would apply.
    """
    arguments = payload.model_dump(mode="json")
    tool_name = _tool_for_window_action(payload.action, WINDOW_CONTROL_TOOL)
    decision = _enforce_policy(tool_name, arguments)
    if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
        return await _hold_until_confirmed(
            db=db,
            tool_name=tool_name,
            arguments=arguments,
            decision=decision,
            action=payload.action.value,
            subject=_window_subject(payload),
            what=_describe_window_call(payload),
        )

    try:
        return await _windows_service.execute_action(
            action=payload.action,
            target=payload.target,
            title=payload.title,
            hwnd=payload.hwnd,
            handle=payload.handle,
            process_name=payload.process_name,
            application_name=payload.application_name,
            visible_only=payload.visible_only,
            x=payload.x,
            y=payload.y,
            width=payload.width,
            height=payload.height,
            snap_direction=payload.snap_direction,
            force=payload.force,
        )
    except (AmbiguousWindowTargetError, InvalidWindowCoordinatesError, WindowNotFoundError) as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except WindowAccessDeniedError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except WindowOperationTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except (WindowOperationFailedError, WindowError) as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected window management error: {err}") from err


@router.post(
    "/windows",
    response_model=WindowOperationsResultData,
    responses={
        202: {"model": PendingConfirmation, "description": "Held until its confirmation is approved; nothing changed."},
        403: {"description": "The user's security policy refuses this call."},
        503: {"description": "The confirmation could not be recorded, so nothing was attempted."},
    },
    summary="Perform window management operation (focus, minimize, maximize, restore, move, resize, snap, close)",
)
async def manage_desktop_window(
    payload: WindowOperationsArgs,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WindowOperationsResultData:
    """Execute controlled window operation on host (backward compatible).

    The same guard as `POST /system/windows/control`, and for the same reason: this alias reached exactly
    the same window service with nothing asked first, so it closed a window that a policy had denied. It
    is asked under `system.window_operations` for the actions that have no tool of their own, so a
    `denied_tools` entry naming either name is honoured on this route as well.
    """
    arguments = payload.model_dump(mode="json")
    tool_name = _tool_for_window_action(payload.action, WINDOW_OPERATIONS_TOOL)
    decision = _enforce_policy(tool_name, arguments)
    if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
        return await _hold_until_confirmed(
            db=db,
            tool_name=tool_name,
            arguments=arguments,
            decision=decision,
            action=payload.action.value,
            subject=_window_subject(payload),
            what=_describe_window_call(payload),
        )

    try:
        res = await _windows_service.execute_action(
            action=payload.action,
            target=payload.target,
            title=payload.title,
            hwnd=payload.hwnd,
            process_name=payload.process_name,
            x=payload.x,
            y=payload.y,
            width=payload.width,
            height=payload.height,
            snap_direction=payload.snap_direction,
            force=payload.force,
        )
        return WindowOperationsResultData(
            action=res.action,
            target=res.target,
            window=res.window,
            previous_state=res.previous_state,
            current_state=res.current_state,
            matched_windows=res.matched_windows,
            status=res.status,
            verified=res.verified,
            message=res.message,
        )
    except (AmbiguousWindowTargetError, InvalidWindowCoordinatesError, WindowNotFoundError) as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except WindowAccessDeniedError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except WindowOperationTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except (WindowOperationFailedError, WindowError) as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected window management error: {err}") from err


@router.post(
    "/files/operations",
    response_model=FileOperationResultData,
    responses={
        202: {"model": PendingConfirmation, "description": "Held until its confirmation is approved; nothing run yet."},
        503: {"description": "The confirmation could not be recorded, so the operation was not attempted."},
    },
    summary="Execute controlled local filesystem operations: rename, copy, move, delete",
)
async def perform_file_operation(
    payload: FileOperationArgs,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> FileOperationResultData:
    """Execute controlled filesystem operation on local host with validation and verification.

    An operation that needs confirmation is held, not executed and not refused. This route used to call the
    file service directly, so a `delete` over HTTP removed a file with no policy evaluation and nothing to
    approve - the exact request the assistant stops and asks about went straight through when it arrived by HTTP
    instead. It now asks: the call is recorded as a one-step task, a confirmation is raised through the same
    service, sweeper and approve/reject routes the assistant's own questions use, and the operation happens only
    if that confirmation is approved - bound to this operation, this source and this destination, so an approval
    for one file is no use for another (see `mj.confirmation.http_gate`). Non-destructive operations and dry runs
    are unaffected.
    """
    # A dry run returns before the service touches disk, so it stays open - checking what a delete
    # would do is the safe way to use this endpoint for one.
    if not payload.dry_run:
        arguments = {
            "operation": payload.operation.value,
            "source": payload.source,
            "destination": payload.destination,
            "force": payload.force,
        }
        decision = _enforce_policy(FILE_OPERATION_TOOL, arguments, target=payload.source)
        if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
            return await _hold_until_confirmed(
                db=db,
                tool_name=FILE_OPERATION_TOOL,
                arguments=arguments,
                decision=decision,
                action=payload.operation.value,
                subject=payload.source,
                what=_describe_file_call(payload),
                destination=payload.destination,
            )

    try:
        return await _file_operations_service.execute_action(
            operation=payload.operation,
            source=payload.source,
            destination=payload.destination,
            force=payload.force,
            dry_run=payload.dry_run,
        )
    except (
        SourceNotFoundError,
        DestinationAlreadyExistsError,
        SourceAndDestinationSameError,
        DestinationParentNotFoundError,
        DirectoryNotEmptyError,
        InvalidPathError,
        PathTraversalError,
    ) as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except (ProtectedPathError, FileAccessDeniedError) as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except FileOperationTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except (FileOperationError, Exception) as err:
        raise HTTPException(status_code=500, detail=f"File operation failed: {err}") from err


async def _hold_until_confirmed(
    db: AsyncSession,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    decision: PermissionDecision,
    action: str,
    subject: str,
    what: str,
    destination: str | None = None,
) -> JSONResponse:
    """Answer with the question instead of doing the work, and nothing changes.

    One helper for every route that asks, rather than one for the file operation alone. The convention is
    the one `POST /system/files/operations` established, and it is the only one that keeps "ask me first"
    worth setting: a policy that decides a call needs confirming has to be able to put the question, and a
    route that answers 200 instead has quietly ignored the setting.

    An approval runs exactly `arguments` through the agent's own loop, or nothing at all; declining or
    letting it run out of time leaves the machine as it was.

    `subject` is what the call is aimed at, as the caller named it - it goes in the answer's `source`
    unchanged, because that is a field callers read back to see what they asked about. `what` is the same
    thing phrased as an instruction, for the title and the message somebody approves.
    """
    said = f"{action} {what}"
    if destination:
        said += f" to '{destination}'"
    try:
        item = await raise_confirmation(
            db=db,
            tool_name=tool_name,
            arguments=dict(arguments),
            title=f"Confirm: {said}",
            description=f"{decision.reason} Approving this carries out exactly one request: {said}.",
            user_request=said,
            risk_level=decision.risk_level,
            target=step_target(dict(arguments)),
        )
    except ConfirmationUnavailableError as err:
        # Neither half could be written, so there is nothing to approve. Saying 202 here would promise an
        # approval that could never be honoured; the request is refused instead, which is what it came to.
        logger.error("Could not raise a confirmation for %s: %s", said, err)
        raise HTTPException(
            status_code=503,
            detail=(
                f"'{action}' needs confirmation and the confirmation could not be recorded, so it was not "
                "attempted. Nothing was changed."
            ),
        ) from err

    return JSONResponse(
        status_code=202,
        content=PendingConfirmation(
            operation=action,
            source=subject,
            destination=destination,
            confirmation_id=item.confirmation_id,
            confirmation_url=f"/confirmations/{item.confirmation_id}",
            expires_at=item.expires_at,
            message=(
                f"Nothing has been done yet: {said} is waiting for confirmation. Approve "
                f"{item.confirmation_id} at /confirmations/{item.confirmation_id} to carry it out, or reject it "
                "there to leave everything as it is."
            ),
        ).model_dump(mode="json"),
    )



