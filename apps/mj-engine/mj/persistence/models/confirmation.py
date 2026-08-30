"""SQLAlchemy model for persistent user confirmation requests and authorization gating."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class ConfirmationRecord(Base):
    """Represents a human-in-the-loop confirmation request persisted in SQLite."""

    __tablename__ = "confirmations"

    confirmation_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"conf_{uuid.uuid4().hex[:16]}",
        index=True,
    )
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(String(256), nullable=False)
    arguments_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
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
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    __table_args__ = (
        Index("ix_confirmations_task_status", "task_id", "status"),
        Index("ix_confirmations_status_expires", "status", "expires_at"),
        Index("ix_confirmations_status_created", "status", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<ConfirmationRecord(id='{self.confirmation_id}', tool='{self.tool_name}', status='{self.status}')>"
