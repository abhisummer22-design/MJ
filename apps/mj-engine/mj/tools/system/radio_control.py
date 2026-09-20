"""RadioControlTool: turn Wi-Fi or Bluetooth on or off, or say whether it is on."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.radios.models import RadioAction, RadioControlArgs, RadioKind
from mj.tools.system.radios.service import RadioError, RadioService


class RadioControlTool(BaseTool):
    """Reads and switches the PC's Wi-Fi and Bluetooth radios.

    Turning a radio off asks the user first (see `security/risk.py`): it can cut the very connection MJ or the
    user is working over. Turning one on, and asking, do not.
    """

    name = "system.radio_control"
    description = (
        "Turn Wi-Fi or Bluetooth on or off, or check whether it is on. Turning one off needs the user's "
        "confirmation first."
    )
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = RadioControlArgs
    default_timeout_seconds = 30.0

    def __init__(self, service: RadioService | None = None) -> None:
        self.service = service or RadioService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        try:
            result = await self.service.execute(
                RadioKind(arguments["radio"]), RadioAction(arguments["action"]), dry_run=dry_run
            )
        except RadioError as err:
            raise ToolExecutionFailedError(self.name, str(err)) from err
        return result.model_dump()
