"""Controlled BrightnessControlTool implementation consuming Phase 2.8 display subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.display.errors import (
    BrightnessDeviceUnavailableError,
    BrightnessNotSupportedError,
    BrightnessOperationTimeoutError,
    BrightnessReadFailedError,
    BrightnessSetFailedError,
    BrightnessValueInvalidError,
    BrightnessVerificationFailedError,
    DisplayBrightnessError,
    MultiMonitorBrightnessNotSupportedError,
)
from mj.tools.system.display.models import BrightnessAction, BrightnessControlArgs
from mj.tools.system.display.service import DisplayBrightnessService


class BrightnessControlTool(BaseTool):
    """Safely reads, modifies, increases, or decreases Windows display brightness."""

    name = "system.brightness_control"
    description = "Control Windows display brightness level: get, set percentage, increase, or decrease"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = BrightnessControlArgs
    default_timeout_seconds = 5.0

    def __init__(self, service: DisplayBrightnessService | None = None) -> None:
        self.service = service or DisplayBrightnessService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate display brightness arguments, execute via service, and return structured result."""
        action = arguments.get("action", "get")
        value = arguments.get("value")

        try:
            result = await self.service.execute_action(
                action=action,
                value=value,
                timeout_seconds=self.default_timeout_seconds,
                dry_run=dry_run,
            )
            return result.model_dump()

        except BrightnessValueInvalidError as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except BrightnessNotSupportedError as err:
            # Report structured unsupported status
            return {
                "action": action,
                "brightness": None,
                "supported": False,
                "status": "FAILED",
                "verified": True,
                "error_code": "BRIGHTNESS_NOT_SUPPORTED",
                "error_message": err.message,
            }
        except (
            BrightnessDeviceUnavailableError,
            BrightnessReadFailedError,
            BrightnessSetFailedError,
            BrightnessVerificationFailedError,
            BrightnessOperationTimeoutError,
            MultiMonitorBrightnessNotSupportedError,
            DisplayBrightnessError,
        ) as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error controlling display brightness: {err}") from err


class GetBrightnessTool(BrightnessControlTool):
    """Convenience tool for querying display brightness."""

    name = "system.get_brightness"
    description = "Retrieve current Windows display brightness percentage and support status"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["action"] = BrightnessAction.GET.value
        return await super().execute(context, args, dry_run=dry_run)


class SetBrightnessTool(BrightnessControlTool):
    """Convenience tool for setting display brightness."""

    name = "system.set_brightness"
    description = "Set Windows display brightness to a specific percentage [0 - 100]"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["action"] = BrightnessAction.SET.value
        if "brightness" in args and "value" not in args:
            args["value"] = args["brightness"]
        elif "level" in args and "value" not in args:
            args["value"] = args["level"]
        # Verified live: Gemini Live sends this exact key when asked for a brightness
        # percentage, despite it never being named in the tool's description.
        elif "percentage" in args and "value" not in args:
            args["value"] = args["percentage"]
        return await super().execute(context, args, dry_run=dry_run)
