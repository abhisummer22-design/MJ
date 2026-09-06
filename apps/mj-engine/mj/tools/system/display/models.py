"""Data models and Pydantic schemas for Windows Display Brightness Control."""

import math
from enum import Enum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, model_validator


class BrightnessAction(str, Enum):
    """Supported display brightness operations."""

    GET = "get"
    SET = "set"
    INCREASE = "increase"
    DECREASE = "decrease"


class BrightnessState(BaseModel):
    """Normalized snapshot of display brightness state."""

    brightness: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Observed brightness percentage [0 - 100], or None if unsupported",
    )
    supported: bool = Field(
        default=True,
        description="Whether software brightness control is supported by the physical display/driver",
    )
    monitor_id: str | None = Field(default=None, description="Primary monitor identifier")
    monitor_name: str | None = Field(default=None, description="Display description or device name")
    min_brightness: int = Field(default=0, ge=0, le=100, description="Minimum supported brightness percentage")
    max_brightness: int = Field(default=100, ge=0, le=100, description="Maximum supported brightness percentage")


class BrightnessControlResultData(BaseModel):
    """Structured response payload returned by system.brightness_control."""

    action: str = Field(..., description="Action performed ('get', 'set', 'increase', 'decrease')")
    brightness: int | None = Field(default=None, ge=0, le=100, description="Current or resulting brightness percentage")
    supported: bool = Field(default=True, description="Whether brightness control is supported on this display")
    previous_brightness: int | None = Field(default=None, description="Brightness percentage prior to modification")
    requested_value: float | None = Field(default=None, description="Requested target or delta percentage")
    status: str = Field(default="COMPLETED", description="Execution status ('COMPLETED', 'FAILED')")
    verified: bool = Field(default=True, description="Whether resulting brightness state was observed and verified")
    error_code: str | None = Field(default=None, description="Structured error code if unsupported or failed")
    monitor_name: str | None = Field(default=None, description="Active monitor description")


class BrightnessControlArgs(BaseModel):
    """Schema for system.brightness_control tool arguments."""

    # Was a plain annotated field before - Pydantic treated it as a real, LLM-visible
    # argument and it leaked into every function-calling schema built from this model
    # (mj/voice/tool_bridge.py). ClassVar keeps it a constant without exposing it.
    DEFAULT_BRIGHTNESS_STEP: ClassVar[float] = 10.0

    action: BrightnessAction = Field(
        default=BrightnessAction.GET,
        description="Brightness action to perform: 'get', 'set', 'increase', 'decrease'",
    )
    value: float | None = Field(
        default=None,
        description="Brightness target percentage (for 'set') or delta percentage (for 'increase' / 'decrease')",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_and_normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        raw_action = data.get("action", "get")
        if hasattr(raw_action, "value"):
            raw_action = raw_action.value
        raw_action = str(raw_action).strip().lower()

        alias_map = {
            "get": BrightnessAction.GET,
            "read": BrightnessAction.GET,
            "status": BrightnessAction.GET,
            "current": BrightnessAction.GET,
            "check": BrightnessAction.GET,
            "set": BrightnessAction.SET,
            "change": BrightnessAction.SET,
            "increase": BrightnessAction.INCREASE,
            "up": BrightnessAction.INCREASE,
            "raise": BrightnessAction.INCREASE,
            "badhao": BrightnessAction.INCREASE,
            "decrease": BrightnessAction.DECREASE,
            "down": BrightnessAction.DECREASE,
            "lower": BrightnessAction.DECREASE,
            "kam": BrightnessAction.DECREASE,
            "ghatao": BrightnessAction.DECREASE,
        }

        if raw_action not in alias_map:
            raise ValueError(
                f"Invalid brightness action '{raw_action}'. Allowed actions: 'get', 'set', 'increase', 'decrease'."
            )
        action_enum = alias_map[raw_action]
        data["action"] = action_enum.value

        raw_val = data.get("value")
        if raw_val is not None:
            try:
                val_float = float(raw_val)
            except (ValueError, TypeError) as err:
                raise ValueError(f"Invalid brightness value '{raw_val}'. Must be a numeric value.") from err

            if math.isnan(val_float) or math.isinf(val_float):
                raise ValueError("Brightness value cannot be NaN or Infinity.")

            if action_enum == BrightnessAction.SET:
                if val_float < 0.0 or val_float > 100.0:
                    raise ValueError(f"Brightness value for 'set' must be between 0 and 100 (received {val_float}).")
                data["value"] = round(val_float, 1)
            elif action_enum in {BrightnessAction.INCREASE, BrightnessAction.DECREASE}:
                if val_float < 0.0 or val_float > 100.0:
                    raise ValueError(f"Brightness delta value must be between 0 and 100 (received {val_float}).")
                data["value"] = round(val_float, 1)
        else:
            if action_enum == BrightnessAction.SET:
                raise ValueError("Brightness 'set' action requires a numeric 'value' between 0 and 100.")
            elif action_enum in {BrightnessAction.INCREASE, BrightnessAction.DECREASE}:
                data["value"] = 10.0  # Default step

        return data
