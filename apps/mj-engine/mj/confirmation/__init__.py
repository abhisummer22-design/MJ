"""Confirmation Engine Module (Phase 1 / Step 1.9)."""

from mj.confirmation.events import (
    ConfirmationRequestedEvent,
    ConfirmationResolvedEvent,
    emit_confirmation_requested,
    emit_confirmation_resolved,
    register_confirmation_listener,
    unregister_confirmation_listener,
)
from mj.confirmation.models import (
    ConfirmationCreateRequest,
    ConfirmationItem,
    ConfirmationResolveRequest,
    ConfirmationResponse,
    sanitize_arguments,
)
from mj.confirmation.policy import (
    VALID_TRANSITIONS,
    ConfirmationError,
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    InvalidConfirmationStateError,
    validate_confirmation_transition,
)
from mj.confirmation.service import ConfirmationService

__all__ = [
    "VALID_TRANSITIONS",
    "ConfirmationCreateRequest",
    "ConfirmationError",
    "ConfirmationExpiredError",
    "ConfirmationItem",
    "ConfirmationNotFoundError",
    "ConfirmationRequestedEvent",
    "ConfirmationResolveRequest",
    "ConfirmationResolvedEvent",
    "ConfirmationResponse",
    "ConfirmationService",
    "InvalidConfirmationStateError",
    "emit_confirmation_requested",
    "emit_confirmation_resolved",
    "register_confirmation_listener",
    "sanitize_arguments",
    "unregister_confirmation_listener",
    "validate_confirmation_transition",
]
