"""Controlled OpenSystemLocationTool implementation consuming Phase 2.4 locations subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.locations.errors import (
    DriveNotFoundError,
    InvalidLocationError,
    KnownFolderUnavailableError,
    LocationError,
    LocationNotFoundError,
)
from mj.tools.system.locations.launcher import LocationLauncher
from mj.tools.system.locations.models import OpenLocationArgs


class OpenSystemLocationTool(BaseTool):
    """Safely opens Windows File Explorer, This PC, local drives, or known system directories."""

    name = "system.open_system_location"
    description = (
        "Open Windows File Explorer, This PC, local drives, or known system directories using controlled validation"
    )
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = OpenLocationArgs
    default_timeout_seconds = 10.0

    def __init__(
        self,
        launcher: LocationLauncher | None = None,
        adapter: BaseSystemAdapter | None = None,
    ) -> None:
        self.launcher = launcher or LocationLauncher(adapter=adapter)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate, resolve, open, and verify the requested system location."""
        target = arguments.get("target") or arguments.get("path") or arguments.get("location")

        if not target or not str(target).strip():
            raise ToolArgumentInvalidError(self.name, "Target location must be provided.")

        try:
            result = await self.launcher.open_location(
                target=str(target).strip(),
                context=context,
                dry_run=dry_run,
            )
            data = dict(result.data)
            data["started"] = result.success
            if "resolved_path" in data and "path" not in data:
                data["path"] = data["resolved_path"]
            if "display_name" in data and "location" not in data:
                data["location"] = data["display_name"]
            return data

        except (DriveNotFoundError, KnownFolderUnavailableError, LocationNotFoundError, InvalidLocationError) as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except LocationError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error opening location: {err}") from err


class OpenFileExplorerTool(OpenSystemLocationTool):
    """Alias tool for opening File Explorer directly."""

    name = "system.open_file_explorer"
    description = "Open Windows File Explorer or browse specific directory"


class OpenLocationTool(OpenSystemLocationTool):
    """Alias tool for opening general system locations."""

    name = "system.open_location"
    description = "Open a local Windows directory, drive, or system location"
