"""Controlled SystemOverviewTool implementation consuming Phase 2.10 overview subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.overview.errors import (
    CpuMetricUnavailableError,
    MemoryMetricUnavailableError,
    SystemOverviewError,
    SystemOverviewTimeoutError,
)
from mj.tools.system.overview.models import OverviewAction, SystemOverviewArgs
from mj.tools.system.overview.service import SystemOverviewService


class SystemOverviewTool(BaseTool):
    """Safely gathers high-level host system health, CPU, RAM, and Task Manager overviews."""

    name = "system.system_overview"
    description = "Retrieve system resource overview: CPU, RAM, top processes, and health status (Task Manager)"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY
    args_schema = SystemOverviewArgs
    default_timeout_seconds = 5.0

    def __init__(self, service: SystemOverviewService | None = None) -> None:
        self.service = service or SystemOverviewService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate system overview arguments, execute via service, and return structured result."""
        try:
            parsed = SystemOverviewArgs.model_validate(arguments)
        except (ValueError, Exception) as err:
            raise ToolArgumentInvalidError(self.name, str(err)) from err

        try:
            result = await self.service.execute_action(
                action=parsed.action,
                top_process_limit=parsed.top_process_limit,
                include_processes=parsed.include_processes,
                include_disk=parsed.include_disk,
                timeout_seconds=self.default_timeout_seconds,
            )
            return result.model_dump()

        except ValueError as err:
            raise ToolArgumentInvalidError(self.name, str(err)) from err
        except SystemOverviewTimeoutError as err:
            raise ToolExecutionFailedError(self.name, f"System overview timed out: {err.message}") from err
        except (CpuMetricUnavailableError, MemoryMetricUnavailableError, SystemOverviewError) as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error generating system overview: {err}") from err


class GetOverviewTool(SystemOverviewTool):
    """Convenience tool for querying system resource overview."""

    name = "system.get_overview"
    description = "Query current system resource summary and health state"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args.setdefault("action", OverviewAction.OVERVIEW.value)
        return await super().execute(context, args, dry_run=dry_run)


class GetResourceOverviewTool(SystemOverviewTool):
    """Convenience tool alias for resource overview."""

    name = "system.resource_overview"
    description = "Inspect system resource utilization and active process summary"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args.setdefault("action", OverviewAction.OVERVIEW.value)
        return await super().execute(context, args, dry_run=dry_run)
