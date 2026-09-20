"""What the radio tool accepts, and which of its calls need the user's say-so."""

from __future__ import annotations

from enum import Enum
from typing import Any, Final

from pydantic import BaseModel, Field, model_validator


class RadioKind(str, Enum):
    """The wireless radios MJ can switch."""

    WIFI = "wifi"
    BLUETOOTH = "bluetooth"


class RadioAction(str, Enum):
    """What to do with a radio."""

    ON = "on"
    OFF = "off"
    STATUS = "status"


_KIND_ALIASES: Final[dict[str, RadioKind]] = {
    "wifi": RadioKind.WIFI,
    "wi_fi": RadioKind.WIFI,
    "wlan": RadioKind.WIFI,
    "wireless": RadioKind.WIFI,
    "bluetooth": RadioKind.BLUETOOTH,
    "bt": RadioKind.BLUETOOTH,
}

_ACTION_ALIASES: Final[dict[str, RadioAction]] = {
    "on": RadioAction.ON,
    "enable": RadioAction.ON,
    "enabled": RadioAction.ON,
    "turn_on": RadioAction.ON,
    "off": RadioAction.OFF,
    "disable": RadioAction.OFF,
    "disabled": RadioAction.OFF,
    "turn_off": RadioAction.OFF,
    "status": RadioAction.STATUS,
    "state": RadioAction.STATUS,
    "get": RadioAction.STATUS,
    "check": RadioAction.STATUS,
}
"""Other ways of saying each value that a model or a caller is likely to use."""


def _key(raw: Any) -> str:
    return str(getattr(raw, "value", raw) or "").strip().lower().replace("-", "_").replace(" ", "_")


def normalize_radio_kind(raw: Any) -> RadioKind | None:
    return _KIND_ALIASES.get(_key(raw))


def normalize_radio_action(raw: Any) -> RadioAction | None:
    return _ACTION_ALIASES.get(_key(raw))


def radio_needs_confirmation(arguments: dict[str, Any] | None) -> bool:
    """Whether the user has to confirm this call: turning a radio off does, turning it on or asking does not.

    Fails towards asking: an action that is missing, misspelt or not recognised counts as turning it off.
    """
    return normalize_radio_action((arguments or {}).get("action")) not in (RadioAction.ON, RadioAction.STATUS)


class RadioControlArgs(BaseModel):
    """Arguments of system.radio_control."""

    radio: RadioKind = Field(..., description="wifi or bluetooth")
    action: RadioAction = Field(..., description="on, off, or status (just report whether it is on)")

    @model_validator(mode="before")
    @classmethod
    def normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        kind = normalize_radio_kind(data.get("radio"))
        action = normalize_radio_action(data.get("action"))
        # An unknown value is left as it is, so the validation error names it.
        if kind:
            cleaned["radio"] = kind.value
        if action:
            cleaned["action"] = action.value
        return cleaned


class RadioControlResultData(BaseModel):
    """What system.radio_control reports."""

    radio: str = Field(..., description="wifi or bluetooth")
    action: str = Field(..., description="on, off or status")
    state: str = Field(..., description="The radio's state now: on, off, disabled or unknown")
    previous_state: str | None = Field(default=None, description="Its state before the change")
    adapter: str | None = Field(default=None, description="The adapter's name, e.g. Wi-Fi")
    status: str = Field(default="COMPLETED", description="COMPLETED or DRY_RUN")
    changed: bool = Field(default=False, description="Whether the radio was switched")
    verified: bool = Field(default=True, description="Whether the new state was read back from Windows")
    message: str = Field(..., description="One sentence saying what happened")
