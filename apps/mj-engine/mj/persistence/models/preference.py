"""SQLAlchemy model for user preferences.

Stored as one JSON document in a single row rather than a column or row per setting:
the whole set is always read and written together, and adding a preference then needs
no schema change - the Pydantic model supplies defaults for anything not yet stored.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base

PREFERENCES_ROW_ID = "user"
"""Identifier of the single preferences row. MJ runs as one person's assistant."""


def utc_now() -> datetime:
    return datetime.now(UTC)


class PreferenceRecord(Base):
    """The user's preference document."""

    __tablename__ = "preferences"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=PREFERENCES_ROW_ID)
    values_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<PreferenceRecord(id='{self.id}', keys={sorted((self.values_json or {}).keys())})>"
