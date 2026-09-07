"""Long-term memory endpoints (Phase 6.9).

MJ has been remembering things since the memory wiring landed, with no way for the user
to see what it kept or take any of it back. These endpoints exist so that what MJ knows
about someone is visible and removable by them.

Forgetting is a soft delete by default: the record is marked FORGOTTEN and stops being
retrieved, which is what "forget this" means operationally. `?permanent=true` removes
the row outright for when the user wants it gone rather than ignored.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.errors import ResourceNotFoundException
from mj.domain.enums import MemoryCategory
from mj.memory.service import MemoryService
from mj.persistence.database import get_db_session
from mj.security.auth import require_auth

router = APIRouter(tags=["memories"], dependencies=[Depends(require_auth)])


class MemoryItemResponse(BaseModel):
    """One thing MJ remembers."""

    memory_id: str = Field(..., description="Identifier of the stored memory")
    category: str = Field(..., description="Memory category")
    content: str = Field(..., description="What MJ remembers, in its own words")
    importance: float = Field(..., description="How important it was judged to be [0-1]")
    source: str = Field(..., description="Where it came from (explicit statement, inference, ...)")
    status: str = Field(..., description="ACTIVE, SUPERSEDED, FORGOTTEN or EXPIRED")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")


class MemoryListResponse(BaseModel):
    """What MJ currently remembers."""

    memories: list[MemoryItemResponse] = Field(default_factory=list, description="Stored memories")
    total: int = Field(default=0, description="How many were returned")


class ForgetResponse(BaseModel):
    """Outcome of forgetting one memory."""

    memory_id: str = Field(..., description="Memory that was forgotten")
    permanent: bool = Field(..., description="Whether the row was deleted rather than marked forgotten")


def _to_response(record) -> MemoryItemResponse:
    return MemoryItemResponse(
        memory_id=record.id,
        category=record.category,
        content=record.content,
        importance=record.importance,
        source=record.source,
        status=record.status,
        created_at=record.created_at.isoformat(),
        updated_at=record.updated_at.isoformat(),
    )


@router.get("/memories", response_model=MemoryListResponse)
async def list_memories(
    db: Annotated[AsyncSession, Depends(get_db_session)],
    category: Annotated[MemoryCategory | None, Query(description="Filter to one category")] = None,
    status: Annotated[str, Query(description="Lifecycle status to list")] = "ACTIVE",
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum memories to return")] = 100,
) -> MemoryListResponse:
    """List what MJ remembers, most important first."""
    records = await MemoryService(db).list_memories(category=category, status=status, limit=limit)
    return MemoryListResponse(memories=[_to_response(r) for r in records], total=len(records))


@router.delete("/memories/{memory_id}", response_model=ForgetResponse)
async def forget_memory(
    memory_id: str,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    permanent: Annotated[bool, Query(description="Delete the row instead of marking it forgotten")] = False,
) -> ForgetResponse:
    """Forget one memory, or delete it outright."""
    service = MemoryService(db)
    removed = await (service.delete(memory_id) if permanent else service.forget(memory_id))
    if not removed:
        raise ResourceNotFoundException(f"Memory '{memory_id}' was not found.")
    return ForgetResponse(memory_id=memory_id, permanent=permanent)
