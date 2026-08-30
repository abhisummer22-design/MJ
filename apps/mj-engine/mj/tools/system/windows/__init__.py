"""Windows Window Management subsystem (Phase 2.11 / P1-2)."""

from mj.tools.system.windows.errors import (
    AmbiguousWindowTargetError,
    InvalidWindowCoordinatesError,
    WindowAccessDeniedError,
    WindowError,
    WindowNotFoundError,
    WindowOperationFailedError,
    WindowOperationTimeoutError,
    WindowVerificationFailedError,
)
from mj.tools.system.windows.models import (
    SnapDirection,
    WindowAction,
    WindowInfo,
    WindowOperationsArgs,
    WindowOperationsResultData,
    WindowRect,
    WindowState,
)
from mj.tools.system.windows.provider import WindowsWindowProvider
from mj.tools.system.windows.service import WindowsWindowService
from mj.tools.system.windows.verifier import WindowsWindowVerifier

__all__ = [
    "AmbiguousWindowTargetError",
    "InvalidWindowCoordinatesError",
    "SnapDirection",
    "WindowAccessDeniedError",
    "WindowAction",
    "WindowError",
    "WindowInfo",
    "WindowNotFoundError",
    "WindowOperationFailedError",
    "WindowOperationTimeoutError",
    "WindowOperationsArgs",
    "WindowOperationsResultData",
    "WindowRect",
    "WindowState",
    "WindowsWindowProvider",
    "WindowsWindowService",
    "WindowsWindowVerifier",
    "WindowVerificationFailedError",
]
