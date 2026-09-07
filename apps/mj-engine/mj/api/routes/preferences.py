"""User preference endpoints (Phase 6.6).

Preferences are applied live: the store caches them and drops that cache on write, so
the next chat turn or voice session picks up the change without a restart.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mj.core.errors import InvalidRequestException
from mj.preferences import (
    ReplyLanguage,
    ReplyStyle,
    UserPreferences,
    VoiceName,
    WakeWord,
    load_preferences,
    save_preferences,
)
from mj.security.auth import require_auth

router = APIRouter(tags=["preferences"], dependencies=[Depends(require_auth)])


class PreferencesResponse(BaseModel):
    """Current preferences plus the choices the UI can offer for each."""

    preferences: UserPreferences = Field(..., description="Current effective preferences")
    options: dict[str, list[str]] = Field(..., description="Allowed values per preference")


class UpdatePreferencesRequest(BaseModel):
    """Partial update - only the supplied fields change."""

    reply_language: ReplyLanguage | None = Field(default=None, description="Language for replies")
    reply_style: ReplyStyle | None = Field(default=None, description="Brief or detailed answers")
    voice_name: VoiceName | None = Field(default=None, description="Voice used for spoken replies")
    memory_capture_enabled: bool | None = Field(
        default=None,
        description="Whether MJ stores facts the user asks it to remember",
    )
    proactive_enabled: bool | None = Field(
        default=None,
        description="Whether MJ surfaces things it noticed without being asked",
    )
    wake_word_enabled: bool | None = Field(
        default=None,
        description="Whether MJ listens continuously for its wake word",
    )
    wake_word: WakeWord | None = Field(default=None, description="Phrase that starts a voice conversation")


def _options() -> dict[str, list[str]]:
    return {
        "reply_language": [v.value for v in ReplyLanguage],
        "reply_style": [v.value for v in ReplyStyle],
        "voice_name": [v.value for v in VoiceName],
        "wake_word": [v.value for v in WakeWord],
    }


@router.get("/preferences", response_model=PreferencesResponse)
async def get_preferences() -> PreferencesResponse:
    """Return the current preferences and the values each one accepts."""
    return PreferencesResponse(preferences=await load_preferences(), options=_options())


@router.put("/preferences", response_model=PreferencesResponse)
async def update_preferences(payload: UpdatePreferencesRequest) -> PreferencesResponse:
    """Update one or more preferences and return the full resulting set."""
    updates = payload.model_dump(exclude_none=True, mode="json")
    if not updates:
        raise InvalidRequestException("No preference values were provided to update.")

    updated = await save_preferences(updates)
    return PreferencesResponse(preferences=updated, options=_options())
