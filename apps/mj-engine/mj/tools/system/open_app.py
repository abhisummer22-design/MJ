"""Controlled OpenApplicationTool implementation consuming Phase 2 discovery and launcher."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.applications.errors import (
    ApplicationAmbiguousError,
    ApplicationLaunchError,
    ApplicationNotFoundError,
    ApplicationTargetInvalidError,
)
from mj.tools.system.applications.launcher import ApplicationLauncher
from mj.tools.system.applications.models import OpenApplicationArgs


class OpenApplicationTool(BaseTool):
    """Safely launches approved local desktop applications using controlled discovery and resolution."""

    name = "system.open_application"
    description = "Launch an approved Windows desktop application using discovery and validation"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.NO_SIDE_EFFECT
    args_schema = OpenApplicationArgs
    default_timeout_seconds = 10.0

    def __init__(
        self,
        launcher: ApplicationLauncher | None = None,
        adapter: BaseSystemAdapter | None = None,
    ) -> None:
        self.launcher = launcher or ApplicationLauncher(adapter=adapter)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate, resolve, launch, and verify the requested application."""
        query = arguments.get("query")
        app_id = arguments.get("application_id")
        app_legacy = arguments.get("application")
        app_name = arguments.get("application_name") or arguments.get("name") or arguments.get("app_name")

        target_query = query or app_legacy or app_name

        if not target_query and not app_id:
            raise ToolArgumentInvalidError(self.name, "Application query or application_id must be provided.")

        try:
            result = await self.launcher.launch(
                query=target_query,
                application_id=app_id,
                context=context,
                dry_run=dry_run,
            )
            # Merge payload to preserve backwards compatibility keys (application, executable, pid, resolved_executable)
            data = dict(result.data)
            if "display_name" in data and "application" not in data:
                data["application"] = data["display_name"]
            if "executable_name" in data and "executable" not in data:
                data["executable"] = data["executable_name"]
            if "executable_name" in data and "resolved_executable" not in data:
                data["resolved_executable"] = data["executable_name"]
            data["started"] = result.success
            return data

        except (ApplicationNotFoundError, ApplicationAmbiguousError, ApplicationTargetInvalidError) as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except ApplicationLaunchError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error launching application: {err}") from err
