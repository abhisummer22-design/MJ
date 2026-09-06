"""Controlled ProcessMonitorTool implementation consuming Phase 2.9 process subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.processes.errors import (
    ProcessAccessDeniedError,
    ProcessError,
    ProcessLimitInvalidError,
    ProcessMonitorTimeoutError,
    ProcessQueryInvalidError,
    ProcessVerificationFailedError,
)
from mj.tools.system.processes.models import ProcessAction, ProcessMonitorArgs
from mj.tools.system.processes.service import ProcessMonitorService


class ProcessMonitorTool(BaseTool):
    """Safely inspects, lists, ranks, searches, and counts running Windows processes."""

    name = "system.process_monitor"
    description = (
        "Inspect, search, rank, and count running Windows background processes by executable/process "
        "name, including CPU and memory usage, PID, and whether a program is running at all. Use this "
        "for 'is X running', 'how much RAM/CPU is X using', or process counts/lists. Do NOT use for "
        "questions about a visible desktop window's on-screen state - use system.find_window for that."
    )
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY
    args_schema = ProcessMonitorArgs
    default_timeout_seconds = 5.0

    def __init__(self, service: ProcessMonitorService | None = None) -> None:
        self.service = service or ProcessMonitorService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate process monitoring arguments, execute via service, and return structured result."""
        try:
            parsed = ProcessMonitorArgs.model_validate(arguments)
        except (ValueError, Exception) as err:
            raise ToolArgumentInvalidError(self.name, str(err)) from err

        try:
            result = await self.service.execute_action(
                action=parsed.action,
                query=parsed.query,
                sort_by=parsed.sort_by,
                limit=parsed.limit,
                pid=parsed.pid,
                timeout_seconds=self.default_timeout_seconds,
            )
            return result.model_dump()

        except (ProcessLimitInvalidError, ProcessQueryInvalidError, ValueError) as err:
            raise ToolArgumentInvalidError(self.name, str(err)) from err
        except ProcessMonitorTimeoutError as err:
            raise ToolExecutionFailedError(self.name, f"Process monitor operation timed out: {err.message}") from err
        except (ProcessAccessDeniedError, ProcessVerificationFailedError, ProcessError) as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error monitoring processes: {err}") from err


class ListProcessesTool(ProcessMonitorTool):
    """Convenience tool for listing running processes."""

    name = "system.list_processes"
    description = "List running system processes with resource metrics"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args.setdefault("action", ProcessAction.LIST.value)
        return await super().execute(context, args, dry_run=dry_run)


class GetProcessesTool(ProcessMonitorTool):
    """Convenience tool for getting active processes."""

    name = "system.get_processes"
    description = "Retrieve active processes on the host machine"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args.setdefault("action", ProcessAction.LIST.value)
        return await super().execute(context, args, dry_run=dry_run)
