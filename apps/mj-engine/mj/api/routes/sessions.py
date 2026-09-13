"""Sessions and conversation history API endpoints."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.session_logger import log_session_activity
from mj.persistence.database import get_db_session
from mj.persistence.service import PersistenceService
from mj.security.auth import require_auth

router = APIRouter(prefix="/sessions", tags=["sessions"], dependencies=[Depends(require_auth)])


class MessageHistoryItem(BaseModel):
    """Schema for historical message in a conversation."""

    id: str = Field(..., description="Unique message ID")
    role: str = Field(..., description="Message role: user, assistant, system")
    content: str = Field(..., description="Message text content")
    created_at: datetime = Field(..., description="Timestamp when message was stored")


class SessionHistoryResponse(BaseModel):
    """Schema for session conversation history response."""

    session_id: str = Field(..., description="Session identifier")
    conversation_id: str | None = Field(default=None, description="Active conversation identifier")
    messages: list[MessageHistoryItem] = Field(default_factory=list, description="Chronological message history")


@router.get("/{session_id}/messages", response_model=SessionHistoryResponse)
async def get_session_history(
    session_id: str,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    limit: int = 100,
) -> SessionHistoryResponse:
    """Retrieve chronological conversation history for a given session."""
    service = PersistenceService(db)
    active_conv, messages = await service.get_session_messages(session_id=session_id, limit=limit, ascending=True)

    log_session_activity(
        session_id=session_id,
        event="HISTORY_REQUEST",
        details=f"messages_count={len(messages)} conv_id={active_conv.id if active_conv else 'none'}",
    )

    if not active_conv:
        return SessionHistoryResponse(
            session_id=session_id,
            conversation_id=None,
            messages=[],
        )

    history_items = [
        MessageHistoryItem(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at,
        )
        for m in messages
    ]

    return SessionHistoryResponse(
        session_id=session_id,
        conversation_id=active_conv.id,
        messages=history_items,
    )


class ClearSessionHistoryResponse(BaseModel):
    """Schema for clearing session message history response."""

    session_id: str = Field(..., description="Session identifier")
    deleted_count: int = Field(..., description="Number of deleted messages")
    status: str = Field(default="cleared", description="Operation status")


@router.delete("/{session_id}/messages", response_model=ClearSessionHistoryResponse)
async def clear_session_history(
    session_id: str,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ClearSessionHistoryResponse:
    """Clear conversation history for a given session."""
    service = PersistenceService(db)
    deleted_count = await service.clear_session_messages(session_id=session_id)

    from mj.context.manager import get_context_manager
    from mj.working_context.manager import get_working_context_manager

    get_context_manager().clear_context(session_id)
    get_working_context_manager().clear(session_id)

    log_session_activity(
        session_id=session_id,
        event="HISTORY_CLEARED",
        details=f"deleted_count={deleted_count}",
    )

    return ClearSessionHistoryResponse(
        session_id=session_id,
        deleted_count=deleted_count,
        status="cleared",
    )

