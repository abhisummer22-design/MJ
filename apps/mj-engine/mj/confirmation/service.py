"""Service coordinating confirmation creation, state machine gating, and resolution."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from mj.confirmation.events import (
    emit_confirmation_requested,
    emit_confirmation_resolved,
)
from mj.confirmation.models import (
    ConfirmationCreateRequest,
    ConfirmationItem,
    sanitize_arguments,
)
from mj.confirmation.policy import (
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    validate_confirmation_transition,
)
from mj.domain.enums import ConfirmationStatus, RiskLevel
from mj.persistence.models.confirmation import ConfirmationRecord
from mj.persistence.repositories.confirmation_repository import ConfirmationRepository


def is_overdue(expires_at: datetime | None, now: datetime | None = None) -> bool:
    """Whether a confirmation's expiry has passed. SQLite hands datetimes back without a zone: they are UTC."""
    if expires_at is None:
        return False
    zoned = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
    return zoned <= (now or datetime.now(UTC))


class ConfirmationService:
    """Core domain service for user confirmation requests and authorization gating."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repository = ConfirmationRepository(db)

    async def request_confirmation(
        self,
        request: ConfirmationCreateRequest,
        confirmation_id: str | None = None,
    ) -> ConfirmationItem:
        """Create and persist a new PENDING confirmation request with sanitized parameters."""
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=request.expires_in_seconds)

        # Sanitize arguments before persistent storage
        clean_args = sanitize_arguments(request.arguments)

        record = await self.repository.create(
            tool_name=request.tool_name,
            risk_level=request.risk_level.value,
            title=request.title,
            description=request.description,
            target=request.target,
            arguments_summary_json=clean_args,
            task_id=request.task_id,
            step_id=request.step_id,
            status=ConfirmationStatus.PENDING.value,
            expires_at=expires_at,
            metadata_json=request.metadata,
            confirmation_id=confirmation_id,
        )

        item = self._record_to_item(record)
        await emit_confirmation_requested(item)
        return item

    async def approve_confirmation(
        self,
        confirmation_id: str,
        resolved_by: str = "user",
    ) -> ConfirmationItem:
        """Approve a PENDING confirmation, unlocking tool/task execution."""
        record = await self.repository.get_by_id(confirmation_id)
        if record is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        # Check expiration before approval. Only a confirmation that is still pending can run out of time: one that
        # was already answered keeps its answer (a second click after the window must not turn APPROVED into EXPIRED).
        now = datetime.now(UTC)
        if record.status == ConfirmationStatus.PENDING.value and is_overdue(record.expires_at, now):
            expired = await self.repository.mark_expired_if_pending(confirmation_id, now)
            if expired is not None:
                await emit_confirmation_resolved(self._record_to_item(expired))
                raise ConfirmationExpiredError(f"Confirmation '{confirmation_id}' has expired and cannot be approved.")
            await self.db.refresh(record)  # answered a moment ago: the state check below says how

        # Validate state machine transition
        current_status = ConfirmationStatus(record.status)
        validate_confirmation_transition(current_status, ConfirmationStatus.APPROVED, confirmation_id)

        # Commit APPROVED status
        updated = await self.repository.update_status(
            confirmation_id=confirmation_id,
            status=ConfirmationStatus.APPROVED.value,
            resolved_by=resolved_by,
            resolved_at=now,
        )
        if updated is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        item = self._record_to_item(updated)
        await emit_confirmation_resolved(item)
        return item

    async def reject_confirmation(
        self,
        confirmation_id: str,
        resolved_by: str = "user",
        reason: str | None = None,
    ) -> ConfirmationItem:
        """Reject a PENDING confirmation, halting execution."""
        record = await self.repository.get_by_id(confirmation_id)
        if record is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        now = datetime.now(UTC)
        current_status = ConfirmationStatus(record.status)
        validate_confirmation_transition(current_status, ConfirmationStatus.REJECTED, confirmation_id)

        if reason:
            record.metadata_json["rejection_reason"] = reason

        updated = await self.repository.update_status(
            confirmation_id=confirmation_id,
            status=ConfirmationStatus.REJECTED.value,
            resolved_by=resolved_by,
            resolved_at=now,
        )
        if updated is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        item = self._record_to_item(updated)
        await emit_confirmation_resolved(item)
        return item

    async def expire_confirmation(self, confirmation_id: str) -> ConfirmationItem:
        """Explicitly expire a confirmation."""
        record = await self.repository.get_by_id(confirmation_id)
        if record is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        now = datetime.now(UTC)
        current_status = ConfirmationStatus(record.status)
        validate_confirmation_transition(current_status, ConfirmationStatus.EXPIRED, confirmation_id)

        updated = await self.repository.update_status(
            confirmation_id=confirmation_id,
            status=ConfirmationStatus.EXPIRED.value,
            resolved_by="system_expiry",
            resolved_at=now,
        )
        if updated is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        item = self._record_to_item(updated)
        await emit_confirmation_resolved(item)
        return item

    async def cancel_confirmation(
        self,
        confirmation_id: str,
        reason: str | None = None,
    ) -> ConfirmationItem:
        """Cancel a pending confirmation when parent task is cancelled."""
        record = await self.repository.get_by_id(confirmation_id)
        if record is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        now = datetime.now(UTC)
        current_status = ConfirmationStatus(record.status)
        validate_confirmation_transition(current_status, ConfirmationStatus.CANCELLED, confirmation_id)

        if reason:
            record.metadata_json["cancellation_reason"] = reason

        updated = await self.repository.update_status(
            confirmation_id=confirmation_id,
            status=ConfirmationStatus.CANCELLED.value,
            resolved_by="system_cancellation",
            resolved_at=now,
        )
        if updated is None:
            raise ConfirmationNotFoundError(f"Confirmation '{confirmation_id}' not found.")

        item = self._record_to_item(updated)
        await emit_confirmation_resolved(item)
        return item

    async def get_confirmation(self, confirmation_id: str) -> ConfirmationItem | None:
        """Retrieve confirmation details by ID."""
        record = await self.repository.get_by_id(confirmation_id)
        if record is None:
            return None
        return self._record_to_item(record)

    async def list_pending_confirmations(
        self,
        task_id: str | None = None,
        limit: int = 50,
    ) -> list[ConfirmationItem]:
        """Fetch the PENDING confirmation requests that can still be answered.

        One whose time has run out is left out even if nothing has marked it expired yet: showing it would only
        offer an approval that is going to be refused.
        """
        if task_id:
            records = await self.repository.get_pending_by_task(task_id)
        else:
            records = await self.repository.list_pending(limit=limit)
        now = datetime.now(UTC)
        return [self._record_to_item(r) for r in records if not is_overdue(r.expires_at, now)]

    async def expire_overdue_confirmations(self, now: datetime | None = None) -> list[ConfirmationItem]:
        """Mark every overdue PENDING confirmation EXPIRED, tell the UI, and return the ones that were expired.

        Expiry used to be checked only when someone tried to approve, and the mark was then rolled back by the very
        error that refused the approval. So an unanswered confirmation stayed PENDING for ever. A confirmation that
        was answered in the meantime is never touched: the mark applies only to one that is still pending.
        """
        moment = now or datetime.now(UTC)
        expired: list[ConfirmationItem] = []
        for record in await self.repository.list_pending_with_expiry():
            if not is_overdue(record.expires_at, moment):
                continue
            updated = await self.repository.mark_expired_if_pending(record.confirmation_id, moment)
            if updated is None:
                continue
            item = self._record_to_item(updated)
            await emit_confirmation_resolved(item)
            expired.append(item)
        return expired

    async def check_and_expire_overdue(self) -> int:
        """Expire all overdue confirmations; how many there were."""
        return len(await self.expire_overdue_confirmations())

    def _record_to_item(self, record: ConfirmationRecord) -> ConfirmationItem:
        """Convert a database ConfirmationRecord to a domain ConfirmationItem DTO."""
        return ConfirmationItem(
            confirmation_id=record.confirmation_id,
            task_id=record.task_id,
            step_id=record.step_id,
            tool_name=record.tool_name,
            risk_level=RiskLevel(record.risk_level),
            title=record.title,
            description=record.description,
            target=record.target,
            arguments_summary=record.arguments_summary_json or {},
            status=ConfirmationStatus(record.status),
            created_at=record.created_at,
            expires_at=record.expires_at,
            resolved_at=record.resolved_at,
            resolved_by=record.resolved_by,
            metadata=record.metadata_json or {},
        )
