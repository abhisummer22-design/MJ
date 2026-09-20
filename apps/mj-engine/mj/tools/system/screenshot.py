"""ScreenshotTool: save a picture of the whole desktop as a PNG."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.capture.models import ScreenshotArgs
from mj.tools.system.capture.service import ScreenshotError, ScreenshotService


class ScreenshotTool(BaseTool):
    """Captures every monitor and saves the picture on this PC; only its path and size are returned."""

    name = "system.screenshot"
    description = (
        "Take a screenshot of the whole screen and save it as a PNG file in the user's Pictures/Screenshots "
        "folder. Optionally wait a few seconds first."
    )
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = ScreenshotArgs
    default_timeout_seconds = 40.0  # up to 10 seconds of waiting, then the capture and the PNG encoding

    def __init__(self, service: ScreenshotService | None = None) -> None:
        self.service = service or ScreenshotService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        try:
            result = await self.service.take(int(arguments.get("delay_seconds") or 0), dry_run=dry_run)
        except ScreenshotError as err:
            raise ToolExecutionFailedError(self.name, str(err)) from err
        return result.model_dump()
