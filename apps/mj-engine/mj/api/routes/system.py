from typing import Annotated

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
from mj.domain.enums import RiskLevel
from mj.persistence.database import get_db_session
from mj.security.auth import require_auth
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.security.policies import SecurityPolicyEvaluator
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.audio.errors import (
    AudioDeviceUnavailableError,
    AudioError,
    VolumeValueInvalidError,
)
from mj.tools.system.audio.models import (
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
    summary="Control Windows master audio volume level and mute state",
)
async def control_system_volume(
    payload: VolumeControlArgs,
) -> VolumeControlResultData:
    """Perform volume mutation (get, set, increase, decrease, mute, unmute)."""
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
    summary="Control Windows display brightness level",
)
async def control_system_brightness(
    payload: BrightnessControlArgs,
) -> BrightnessControlResultData:
    """Perform brightness mutation (get, set, increase, decrease)."""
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
    summary="Controlled Windows window management: list, active, find, focus, minimize, maximize, restore, close, move, resize, snap",
)
async def control_desktop_window(
    payload: WindowControlArgs,
) -> WindowControlResultData:
    """Execute controlled window management action on host."""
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
    summary="Perform window management operation (focus, minimize, maximize, restore, move, resize, snap, close)",
)
async def manage_desktop_window(
    payload: WindowOperationsArgs,
) -> WindowOperationsResultData:
    """Execute controlled window operation on host (backward compatible)."""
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
        decision = SecurityPolicyEvaluator().evaluate(
            PermissionEvaluationInput(
                tool_name=FILE_OPERATION_TOOL,
                target=payload.source,
                action_arguments=arguments,
            )
        )
        if decision.decision == PermissionDecisionType.DENY:
            raise HTTPException(
                status_code=403,
                detail=decision.reason or f"Operation not permitted: {payload.operation.value}",
            )
        if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
            return await _hold_until_confirmed(payload, decision.risk_level, decision.reason, arguments, db)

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
    payload: FileOperationArgs,
    risk_level: RiskLevel,
    reason: str,
    arguments: dict[str, object],
    db: AsyncSession,
) -> JSONResponse:
    """Answer with the question instead of doing the work, and nothing on disk changes.

    An approval for this confirmation runs exactly `arguments` through the agent's own loop, or does not run at
    all; declining or letting it run out of time leaves the file as it is.
    """
    source = payload.source
    operation = payload.operation.value
    what = f"{operation} '{source}'"
    if payload.destination:
        what += f" to '{payload.destination}'"
    try:
        item = await raise_confirmation(
            db=db,
            tool_name=FILE_OPERATION_TOOL,
            arguments=dict(arguments),
            title=f"Confirm: {operation} {source}",
            description=f"{reason} Approving this runs exactly one operation: {what}.",
            user_request=f"{operation} {source}",
            risk_level=risk_level,
            target=step_target(dict(arguments)),
        )
    except ConfirmationUnavailableError as err:
        # Neither half could be written, so there is nothing to approve. Saying 202 here would promise an
        # approval that could never be honoured; the operation is refused instead, which is what it came to.
        logger.error("Could not raise a confirmation for %s: %s", what, err)
        raise HTTPException(
            status_code=503,
            detail=(
                f"'{operation}' needs confirmation and the confirmation could not be recorded, so it was not "
                "attempted. Nothing was changed."
            ),
        ) from err

    return JSONResponse(
        status_code=202,
        content=PendingConfirmation(
            operation=operation,
            source=source,
            destination=payload.destination,
            confirmation_id=item.confirmation_id,
            confirmation_url=f"/confirmations/{item.confirmation_id}",
            expires_at=item.expires_at,
            message=(
                f"Nothing has been done yet: {what} is waiting for confirmation. Approve "
                f"{item.confirmation_id} at /confirmations/{item.confirmation_id} to carry it out, or reject it "
                "there to leave everything as it is."
            ),
        ).model_dump(mode="json"),
    )



