"""SQLAlchemy model for the append-only log of destructive long-term memory operations.

A permanent memory delete removes the row outright: there is no status left behind and no timestamp
anywhere that says it happened. Recovering a copy of a live database once turned up two memory IDs
that had plainly been written and were then gone, with nothing in the file to say who took them or
when. This table is the answer to that, and it is deliberately the hardest table in the schema to
empty.

Append-only is enforced by the database, not by convention. `install_append_only_triggers` puts
BEFORE DELETE and BEFORE UPDATE triggers on the table that abort the statement, so the rows cannot be
removed or rewritten by raw SQL, by a repository bug, or by anything added to this codebase later. A
trail that can be quietly edited is not a trail. An operator who genuinely needs the records gone has
to drop the triggers first, which is a visible, deliberate act rather than a side effect.

The row that was deleted is kept in `snapshot_json`. Without it the log would answer "something was
removed" and not "what", which is the half of the question that matters.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base

# The actions that take a memory out of what the user can see or what MJ will use. Kept here rather
# than spelled out at each call site so the log can be read as a closed set.
ACTION_DELETED = "MEMORY_DELETED"
ACTION_FORGOTTEN = "MEMORY_FORGOTTEN"
ACTION_SUPERSEDED = "MEMORY_SUPERSEDED"

# Who did it. MJ is a single-user local app behind one ephemeral session token, so there is no
# per-person identity to record - and the token itself is a secret and is never written down. What
# can honestly be answered is which principal acted: the person through the app, or MJ acting on its
# own. `source` narrows that to the exact entry point.
ACTOR_LOCAL_USER = "local_user"
ACTOR_MJ = "mj"


def utc_now() -> datetime:
    return datetime.now(UTC)


class MemoryAuditRecord(Base):
    """One destructive memory operation, kept permanently."""

    __tablename__ = "memory_audit_log"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"maud_{uuid.uuid4().hex[:16]}",
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    memory_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    """The memory that was acted on. Still meaningful after a hard delete, which is the point."""
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    """The entry point that did it, e.g. 'api:DELETE /memories/{id}' or 'memory.remember'."""
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    """The memory as it was immediately before the operation, so a deleted row stays readable."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
        index=True,
    )

    __table_args__ = (
        Index("ix_memory_audit_memory_created", "memory_id", "created_at"),
        Index("ix_memory_audit_action_created", "action", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<MemoryAuditRecord(action='{self.action}', memory_id='{self.memory_id}', actor='{self.actor}')>"


# The table and its protection are declared together so the two cannot drift apart. A future append-only
# table gets the same treatment by adding its DDL here.
_APPEND_ONLY_TRIGGERS: tuple[str, ...] = (
    f"""
    CREATE TRIGGER IF NOT EXISTS memory_audit_log_block_delete
    BEFORE DELETE ON {MemoryAuditRecord.__tablename__}
    BEGIN
        SELECT RAISE(ABORT, 'memory_audit_log is append-only: audit records cannot be deleted');
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS memory_audit_log_block_update
    BEFORE UPDATE ON {MemoryAuditRecord.__tablename__}
    BEGIN
        SELECT RAISE(ABORT, 'memory_audit_log is append-only: audit records cannot be modified');
    END
    """,
)


def install_append_only_triggers(sync_conn: object) -> None:
    """Make the audit log impossible to delete from or rewrite, on an existing database too.

    Called from `DatabaseManager.init_db`, so a database that already exists picks the triggers up on
    the next start alongside the new table. `CREATE TRIGGER IF NOT EXISTS` keeps it safe to run on
    every startup. No-op on anything that is not SQLite, which has no RAISE().
    """
    from sqlalchemy import text

    table_exists = sync_conn.execute(  # type: ignore[attr-defined]
        text("SELECT name FROM sqlite_master WHERE type = 'table' AND name = :name"),
        {"name": MemoryAuditRecord.__tablename__},
    ).fetchone()
    if not table_exists:
        # create_all() runs first and makes the table; there is nothing to protect yet.
        return

    for ddl in _APPEND_ONLY_TRIGGERS:
        sync_conn.execute(text(ddl))  # type: ignore[attr-defined]
