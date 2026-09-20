"""API endpoints for user confirmation requests and authorization gating."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from mj.confirmation.models import (
    ConfirmationItem,
    ConfirmationResolveRequest,
    ConfirmationResponse,
)
from mj.confirmation.policy import (
    ConfirmationExpiredError,
    ConfirmationNotFoundError,
    InvalidConfirmationStateError,
)
from mj.confirmation.service import ConfirmationService
from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.persistence.database import get_db_session
from mj.security.auth import require_auth

router = APIRouter(prefix="/confirmations", tags=["confirmations"], dependencies=[Depends(require_auth)])
logger = get_logger("mj.confirmations")


def _settle_in_background(item: ConfirmationItem, request: Request, *, announce: bool | None = None) -> None:
    """Now that the answer is recorded, act on it without holding this request open.

    Approving used to only mark the row, so an approved action never ran. This hands the answer to the agent,
    which continues the waiting task (approved) or drops it (declined, or expired). A failure to do so must not
    turn a recorded answer into an error response.
    """
    try:
        from mj.agent.controller import get_default_agent_controller

        settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
        get_default_agent_controller().schedule_confirmation_outcome(item, settings=settings, announce=announce)
    except Exception:
        logger.exception("Could not act on the answer to confirmation %s", item.confirmation_id)


def _item_to_response(item: ConfirmationItem) -> ConfirmationResponse:
    """Convert domain ConfirmationItem to public ConfirmationResponse."""
    return ConfirmationResponse(
        confirmation_id=item.confirmation_id,
        task_id=item.task_id,
        step_id=item.step_id,
        tool_name=item.tool_name,
        risk_level=item.risk_level.value,
        title=item.title,
        description=item.description,
        target=item.target,
        arguments_summary=item.arguments_summary,
        status=item.status.value,
        created_at=item.created_at,
        expires_at=item.expires_at,
        resolved_at=item.resolved_at,
        resolved_by=item.resolved_by,
        metadata=item.metadata,
    )


@router.get(
    "/pending",
    response_model=list[ConfirmationResponse],
    summary="List active pending confirmations",
)
async def list_pending_confirmations(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    task_id: str | None = Query(default=None, description="Optional task ID filter"),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[ConfirmationResponse]:
    """Retrieve all confirmations currently awaiting user response.

    The app asks for this when it connects, to show a question that was raised while it was closed. Anything that
    ran out of time in the meantime is expired first, so it is neither offered nor left holding its task.
    """
    service = ConfirmationService(db)
    expired = await service.expire_overdue_confirmations()
    if expired:
        await db.commit()  # keep the mark before the background work below starts writing too
        for item in expired:
            _settle_in_background(item, request)
    items = await service.list_pending_confirmations(task_id=task_id, limit=limit)
    return [_item_to_response(item) for item in items]


@router.get(
    "/{confirmation_id}",
    response_model=ConfirmationResponse,
    summary="Get confirmation details",
)
async def get_confirmation(
    confirmation_id: str,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ConfirmationResponse:
    """Retrieve full details of a specific confirmation."""
    service = ConfirmationService(db)
    item = await service.get_confirmation(confirmation_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Confirmation '{confirmation_id}' not found.",
        )
    return _item_to_response(item)


@router.post(
    "/{confirmation_id}/approve",
    response_model=ConfirmationResponse,
    summary="Approve confirmation",
)
async def approve_confirmation(
    confirmation_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    payload: ConfirmationResolveRequest | None = None,
) -> ConfirmationResponse:
    """Explicitly authorize high-risk tool/task execution, and carry it out."""
    service = ConfirmationService(db)
    resolved_by = payload.resolved_by if payload else "user"

    try:
        item = await service.approve_confirmation(confirmation_id, resolved_by=resolved_by)
        _settle_in_background(item, request)
        return _item_to_response(item)
    except ConfirmationNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except ConfirmationExpiredError as e:
        # The service has marked it EXPIRED; the error raised below would roll that mark back with the rest of this
        # request, leaving it PENDING for ever. Keep it, then let go of the task that was waiting, and say so: this
        # person just tried to approve, so they are owed an explanation whatever the age of the question.
        await db.commit()
        expired = await service.get_confirmation(confirmation_id)
        if expired is not None:
            _settle_in_background(expired, request, announce=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    except InvalidConfirmationStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post(
    "/{confirmation_id}/reject",
    response_model=ConfirmationResponse,
    summary="Reject confirmation",
)
async def reject_confirmation(
    confirmation_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    payload: ConfirmationResolveRequest | None = None,
) -> ConfirmationResponse:
    """Explicitly reject and halt high-risk tool/task execution."""
    service = ConfirmationService(db)
    resolved_by = payload.resolved_by if payload else "user"
    reason = payload.reason if payload else None

    try:
        item = await service.reject_confirmation(confirmation_id, resolved_by=resolved_by, reason=reason)
        _settle_in_background(item, request)
        return _item_to_response(item)
    except ConfirmationNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except InvalidConfirmationStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
