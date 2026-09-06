"""SQLAlchemy model for persisted agent tasks.

Tasks lived only in memory before this, so an interrupted or crashed task was gone -
there was nothing to pause, resume, or recover after a restart. Steps are stored as
JSON on the task row rather than a child table: a step is only ever meaningful inside
its own task, and the whole plan is always read and written together.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class TaskRecord(Base):
    """A task and its execution plan, persisted so it can outlive the process."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"task_{uuid.uuid4().hex[:8]}",
        index=True,
    )
    session_id: Mapped[str] = mapped_column(String(64), default="default-session", nullable=False, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="CREATED", nullable=False, index=True)
    current_step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    steps_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)

    __table_args__ = (
        Index("ix_tasks_status_created", "status", "created_at"),
        Index("ix_tasks_session_status", "session_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<TaskRecord(id='{self.id}', status='{self.status}', steps={len(self.steps_json or [])})>"
