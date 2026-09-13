"""Models for proactive suggestions (Phase 6.6 preference, Phase 6.7 feature).

A suggestion is something MJ noticed, never something MJ did. Nothing in this module
executes anything: an action names what the *user* can choose to trigger, and that
trigger goes through the same permission-checked endpoints as any other request.
"""

from enum import Enum

from pydantic import BaseModel, Field


class SuggestionKind(str, Enum):
    """What kind of observation produced a suggestion."""

    RESUMABLE_TASK = "resumable_task"
    FAILED_TASK = "failed_task"
    SYSTEM_HEALTH = "system_health"
    PENDING_CONFIRMATION = "pending_confirmation"


class SuggestionAction(str, Enum):
    """What the user can choose to do about a suggestion.

    NONE means the suggestion is purely informational - MJ is telling the user
    something, not offering to act.
    """

    NONE = "none"
    RESUME_TASK = "resume_task"
    RETRY_TASK = "retry_task"
    CANCEL_TASK = "cancel_task"
    DISMISS_TASK = "dismiss_task"
    REVIEW_CONFIRMATIONS = "review_confirmations"


class SuggestionSeverity(str, Enum):
    """How much attention a suggestion deserves."""

    INFO = "info"
    WARNING = "warning"


class Suggestion(BaseModel):
    """One thing MJ noticed and is surfacing for the user to decide about."""

    id: str = Field(..., min_length=1, description="Stable identifier for this suggestion")
    kind: SuggestionKind = Field(..., description="Which observer produced it")
    title: str = Field(..., min_length=1, description="One-line summary")
    detail: str = Field(default="", description="Supporting detail")
    severity: SuggestionSeverity = Field(default=SuggestionSeverity.INFO, description="Attention level")
    action: SuggestionAction = Field(
        default=SuggestionAction.NONE,
        description="What the user may trigger; never performed automatically",
    )
    action_target: str | None = Field(
        default=None,
        description="Identifier the action applies to, such as a task id",
    )
    secondary_action: SuggestionAction | None = Field(
        default=None,
        description="Optional secondary action user may trigger (e.g. cancel for paused task, dismiss for failed task)",
    )
    status: str | None = Field(
        default=None,
        description="Underlying task status if applicable",
    )
