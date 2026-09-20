"""PowerControlTool: lock the screen, sleep, hibernate, sign out, restart or shut down the PC."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.power.models import PowerAction, PowerControlArgs
from mj.tools.system.power.service import PowerActionError, PowerService


class PowerControlTool(BaseTool):
    """Changes the PC's power state or ends the user's session.

    Which of these need the user's confirmation is decided by the security policy (see `security/risk.py`),
    from the action asked for: locking and sleeping do not, signing out, restarting and shutting down do.
    """

    name = "system.power_control"
    description = (
        "Lock the screen, put the PC to sleep, hibernate, sign out, restart or shut it down, or cancel a "
        "shutdown or restart that is counting down. Restart, shutdown and sign out always need the "
        "user's confirmation first."
    )
    risk_level = RiskLevel.HIGH
    side_effect = SideEffectType.IRREVERSIBLE_SIDE_EFFECT
    args_schema = PowerControlArgs
    default_timeout_seconds = 30.0

    def __init__(self, service: PowerService | None = None) -> None:
        self.service = service or PowerService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        action = PowerAction(arguments["action"])
        try:
            result = await self.service.execute(action, arguments.get("delay_seconds"), dry_run=dry_run)
        except PowerActionError as err:
            raise ToolExecutionFailedError(self.name, str(err)) from err
        return result.model_dump()
