"""What the power tool accepts, and which of its actions need the user's say-so."""

from __future__ import annotations

from enum import Enum
from typing import Any, Final

from pydantic import BaseModel, Field, model_validator


class PowerAction(str, Enum):
    """What can be done to the PC's power state or session."""

    LOCK = "lock"
    SLEEP = "sleep"
    HIBERNATE = "hibernate"
    SIGN_OUT = "sign_out"
    RESTART = "restart"
    SHUTDOWN = "shutdown"
    CANCEL = "cancel"


_ALIASES: Final[dict[str, PowerAction]] = {
    "lock": PowerAction.LOCK,
    "lock_screen": PowerAction.LOCK,
    "lock_pc": PowerAction.LOCK,
    "lock_computer": PowerAction.LOCK,
    "lock_workstation": PowerAction.LOCK,
    "sleep": PowerAction.SLEEP,
    "suspend": PowerAction.SLEEP,
    "standby": PowerAction.SLEEP,
    "hibernate": PowerAction.HIBERNATE,
    "sign_out": PowerAction.SIGN_OUT,
    "signout": PowerAction.SIGN_OUT,
    "log_off": PowerAction.SIGN_OUT,
    "logoff": PowerAction.SIGN_OUT,
    "log_out": PowerAction.SIGN_OUT,
    "logout": PowerAction.SIGN_OUT,
    "restart": PowerAction.RESTART,
    "reboot": PowerAction.RESTART,
    "shutdown": PowerAction.SHUTDOWN,
    "shut_down": PowerAction.SHUTDOWN,
    "power_off": PowerAction.SHUTDOWN,
    "poweroff": PowerAction.SHUTDOWN,
    "turn_off": PowerAction.SHUTDOWN,
    "cancel": PowerAction.CANCEL,
    "abort": PowerAction.CANCEL,
    "cancel_shutdown": PowerAction.CANCEL,
    "abort_shutdown": PowerAction.CANCEL,
    "stop_shutdown": PowerAction.CANCEL,
}
"""Other ways of saying each action that a model or a caller is likely to use."""


def normalize_power_action(raw: Any) -> PowerAction | None:
    """The action a value stands for, or None if it is not one this tool knows."""
    text = str(getattr(raw, "value", raw) or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _ALIASES.get(text)


def power_confirmation_tier(arguments: dict[str, Any] | None) -> str:
    """How much the user has to say about this call: 'none', 'suspend' or 'confirm'.

    Fails towards asking: an action that is missing, misspelt or not recognised is treated as the most
    destructive one, so a spelling the tool later understands as a shutdown can never slip past the check.
    """
    action = normalize_power_action((arguments or {}).get("action"))
    if action in (PowerAction.LOCK, PowerAction.CANCEL):
        return "none"
    if action in (PowerAction.SLEEP, PowerAction.HIBERNATE):
        return "suspend"
    return "confirm"


class PowerControlArgs(BaseModel):
    """Arguments of system.power_control."""

    action: PowerAction = Field(
        ...,
        description="What to do. cancel stops a shutdown or restart that is counting down.",
    )
    delay_seconds: int | None = Field(
        default=None,
        ge=0,
        le=300,
        description="Seconds to wait before a shutdown or restart happens. Leave out for the default.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        action = normalize_power_action(data.get("action"))
        # An unknown value is left as it is, so the validation error names it.
        return {**data, "action": action.value} if action else data


class PowerControlResultData(BaseModel):
    """What system.power_control reports."""

    action: str = Field(..., description="The action that was carried out or scheduled")
    status: str = Field(..., description="COMPLETED, SCHEDULED, NOTHING_TO_CANCEL or DRY_RUN")
    delay_seconds: int | None = Field(default=None, description="Seconds until it happens, when it is scheduled")
    message: str = Field(..., description="One sentence saying what happened")
