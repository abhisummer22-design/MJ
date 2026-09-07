"""Proactive suggestion endpoint (Phase 6.7).

Read-only by design. This returns what MJ noticed; acting on a suggestion is a
separate, explicit call the user makes (resuming a task, reviewing a confirmation),
and those go through the existing permission-checked endpoints.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mj.preferences import load_preferences
from mj.proactive import Suggestion, collect_suggestions
from mj.security.auth import require_auth

router = APIRouter(tags=["proactive"], dependencies=[Depends(require_auth)])


class SuggestionsResponse(BaseModel):
    """Current suggestions, and whether proactive assistance is switched on at all."""

    enabled: bool = Field(..., description="Whether the user has opted into proactive assistance")
    suggestions: list[Suggestion] = Field(default_factory=list, description="What MJ noticed")


@router.get("/proactive/suggestions", response_model=SuggestionsResponse)
async def get_suggestions() -> SuggestionsResponse:
    """Return what MJ has noticed, or nothing when the user has not opted in."""
    preferences = await load_preferences()
    return SuggestionsResponse(
        enabled=preferences.proactive_enabled,
        suggestions=await collect_suggestions(),
    )
