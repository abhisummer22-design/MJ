"""Data models and schemas for Windows Volume Control."""

import math
from enum import Enum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


class VolumeAction(str, Enum):
    """Supported volume control operations."""

    GET = "get"
    SET = "set"
    INCREASE = "increase"
    DECREASE = "decrease"
    MUTE = "mute"
    UNMUTE = "unmute"


class VolumeState(BaseModel):
    """Normalized snapshot of master system volume and mute state."""

    volume: int = Field(..., ge=0, le=100, description="Normalized volume percentage [0 - 100]")
    muted: bool = Field(..., description="Whether system master audio is muted")


class VolumeControlResultData(BaseModel):
    """Structured response payload returned by system.volume_control."""

    action: str = Field(..., description="Action performed ('get', 'set', 'increase', 'decrease', 'mute', 'unmute')")
    volume: int = Field(..., ge=0, le=100, description="Current or resulting volume percentage [0 - 100]")
    muted: bool = Field(..., description="Current or resulting mute state")
    previous_volume: int | None = Field(default=None, description="Volume percentage prior to modification")
    previous_muted: bool | None = Field(default=None, description="Mute state prior to modification")
    requested_value: float | int | None = Field(default=None, description="Requested target or delta value")
    status: str = Field(default="COMPLETED", description="Execution status")
    verified: bool = Field(default=True, description="Whether resulting audio state was observed and verified")


class VolumeControlArgs(BaseModel):
    """Schema for system.volume_control tool arguments."""

    # Was a plain annotated field before - Pydantic treated it as a real, LLM-visible
    # argument and it leaked into every function-calling schema built from this model
    # (mj/voice/tool_bridge.py). ClassVar keeps it a constant without exposing it.
    DEFAULT_VOLUME_STEP: ClassVar[float] = 10.0

    action: VolumeAction = Field(
        default=VolumeAction.GET,
        description="Volume action to perform: 'get', 'set', 'increase', 'decrease', 'mute', 'unmute'",
    )
    value: float | None = Field(
        default=None,
        description="Volume target percentage (for 'set') or delta percentage (for 'increase' / 'decrease')",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_and_normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        # Normalize action string
        raw_action = data.get("action", "get")
        if hasattr(raw_action, "value"):
            raw_action = raw_action.value
        raw_action = str(raw_action).strip().lower()
        alias_map = {
            "get": VolumeAction.GET,
            "read": VolumeAction.GET,
            "status": VolumeAction.GET,
            "current": VolumeAction.GET,
            "set": VolumeAction.SET,
            "change": VolumeAction.SET,
            "increase": VolumeAction.INCREASE,
            "up": VolumeAction.INCREASE,
            "raise": VolumeAction.INCREASE,
            "badhao": VolumeAction.INCREASE,
            "decrease": VolumeAction.DECREASE,
            "down": VolumeAction.DECREASE,
            "lower": VolumeAction.DECREASE,
            "kam": VolumeAction.DECREASE,
            "mute": VolumeAction.MUTE,
            "unmute": VolumeAction.UNMUTE,
        }

        if raw_action not in alias_map:
            raise ValueError(
                f"Invalid volume action '{raw_action}'. Allowed actions: 'get', 'set', 'increase', 'decrease', 'mute', 'unmute'."
            )
        action_enum = alias_map[raw_action]
        data["action"] = action_enum.value

        # Handle value parameter
        raw_val = data.get("value")
        if raw_val is not None:
            try:
                val_float = float(raw_val)
            except (ValueError, TypeError) as err:
                raise ValueError(f"Invalid volume value '{raw_val}'. Must be a numeric value.") from err

            if math.isnan(val_float) or math.isinf(val_float):
                raise ValueError("Volume value cannot be NaN or Infinity.")

            if action_enum == VolumeAction.SET:
                if val_float < 0.0 or val_float > 100.0:
                    raise ValueError(f"Volume value for 'set' must be between 0 and 100 (received {val_float}).")
                data["value"] = round(val_float, 1)
            elif action_enum in {VolumeAction.INCREASE, VolumeAction.DECREASE}:
                if val_float < 0.0 or val_float > 100.0:
                    raise ValueError(f"Volume delta value must be between 0 and 100 (received {val_float}).")
                data["value"] = round(val_float, 1)
        else:
            if action_enum == VolumeAction.SET:
                raise ValueError("Volume 'set' action requires a numeric 'value' between 0 and 100.")
            elif action_enum in {VolumeAction.INCREASE, VolumeAction.DECREASE}:
                data["value"] = 10.0  # Default step

        return data
