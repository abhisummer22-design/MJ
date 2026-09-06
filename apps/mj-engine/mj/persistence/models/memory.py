"""SQLAlchemy model for persistent long-term memories."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class MemoryRecord(Base):
    """Represents a long-term memory record persisted in SQLite."""

    __tablename__ = "memories"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"mem_{uuid.uuid4().hex[:16]}",
        index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_content: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    subject_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    importance: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="USER_EXPLICIT", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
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
        default=None,
    )
    embedding: Mapped[list[float] | None] = mapped_column(
        JSON,
        nullable=True,
        default=None,
    )
    """Local sentence-embedding vector for semantic similarity ranking. None for records
    stored before this field existed, or if embedding generation failed - scoring falls
    back to lexical-only ranking for those records."""

    __table_args__ = (
        Index("ix_memories_category_status", "category", "status"),
        Index("ix_memories_status_created", "status", "created_at"),
        Index("ix_memories_subject_status", "subject_key", "status"),
    )

    def __repr__(self) -> str:
        return f"<MemoryRecord(id='{self.id}', category='{self.category}', status='{self.status}')>"
