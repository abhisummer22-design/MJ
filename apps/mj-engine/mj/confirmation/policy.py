"""State machine transition validation, policies, and domain exceptions for confirmations."""

from mj.domain.enums import ConfirmationStatus


class ConfirmationError(Exception):
    """Base exception for confirmation domain errors."""


class ConfirmationNotFoundError(ConfirmationError):
    """Raised when confirmation ID does not exist."""


class InvalidConfirmationStateError(ConfirmationError):
    """Raised when an illegal state machine transition is attempted."""


class ConfirmationExpiredError(ConfirmationError):
    """Raised when an operation is attempted on an expired confirmation."""


# Allowed state transitions: only PENDING can transition to terminal states
VALID_TRANSITIONS: dict[ConfirmationStatus, set[ConfirmationStatus]] = {
    ConfirmationStatus.PENDING: {
        ConfirmationStatus.APPROVED,
        ConfirmationStatus.REJECTED,
        ConfirmationStatus.EXPIRED,
        ConfirmationStatus.CANCELLED,
    },
    ConfirmationStatus.APPROVED: set(),
    ConfirmationStatus.REJECTED: set(),
    ConfirmationStatus.EXPIRED: set(),
    ConfirmationStatus.CANCELLED: set(),
}


def validate_confirmation_transition(
    current_status: ConfirmationStatus,
    target_status: ConfirmationStatus,
    confirmation_id: str,
) -> None:
    """Validate that the state transition from current_status to target_status is legal.

    Raises:
        InvalidConfirmationStateError: If transition is not permitted.
    """
    allowed_targets = VALID_TRANSITIONS.get(current_status, set())
    if target_status not in allowed_targets:
        raise InvalidConfirmationStateError(
            f"Cannot transition confirmation '{confirmation_id}' from '{current_status.value}' to '{target_status.value}'. "
            f"Allowed transitions from '{current_status.value}': {[s.value for s in allowed_targets] or 'None (Terminal state)'}."
        )
