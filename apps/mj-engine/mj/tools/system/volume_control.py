"""Controlled VolumeControlTool implementation consuming Phase 2.7 audio subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.audio.errors import (
    AudioDeviceUnavailableError,
    AudioError,
    VolumeOperationTimeoutError,
    VolumeReadFailedError,
    VolumeSetFailedError,
    VolumeValueInvalidError,
    VolumeVerificationFailedError,
)
from mj.tools.system.audio.models import VolumeAction, VolumeControlArgs
from mj.tools.system.audio.service import AudioVolumeService


class VolumeControlTool(BaseTool):
    """Safely reads, modifies, mutes, or restores Windows master audio volume."""

    name = "system.volume_control"
    description = "Control Windows master volume level: get, set percentage, increase, decrease, mute, or unmute"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = VolumeControlArgs
    default_timeout_seconds = 5.0

    def __init__(self, service: AudioVolumeService | None = None) -> None:
        self.service = service or AudioVolumeService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate audio operation arguments, execute via service, and return structured result."""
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

        except VolumeValueInvalidError as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except AudioDeviceUnavailableError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except (VolumeReadFailedError, VolumeSetFailedError, VolumeVerificationFailedError, VolumeOperationTimeoutError) as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except AudioError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error controlling volume: {err}") from err


class GetVolumeTool(VolumeControlTool):
    """Convenience tool for querying master volume."""

    name = "system.get_volume"
    description = "Retrieve current Windows master volume percentage and mute state"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["action"] = VolumeAction.GET.value
        return await super().execute(context, args, dry_run=dry_run)


class SetVolumeTool(VolumeControlTool):
    """Convenience tool for setting master volume."""

    name = "system.set_volume"
    description = "Set Windows master volume to a specific percentage [0 - 100]"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["action"] = VolumeAction.SET.value
        if "volume" in args and "value" not in args:
            args["value"] = args["volume"]
        elif "level" in args and "value" not in args:
            args["value"] = args["level"]
        elif "percentage" in args and "value" not in args:
            args["value"] = args["percentage"]
        return await super().execute(context, args, dry_run=dry_run)
