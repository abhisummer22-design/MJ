"""SQLAlchemy models for the on-disk document index.

Two tables, not one, and the split is the whole design:

* ``indexed_files`` is the *document manifest*: exactly one row per file MJ has looked at, holding
  its identity, its mtime, size and content hash. Change detection is a single indexed row read per
  file, and a file that produced no chunks (an empty file, one that read as binary) still has a row,
  so it is not re-read on every run forever.

* ``document_chunks`` is the *searchable content*: one row per passage, keyed by
  ``(source_path, chunk_index)``. That pair is UNIQUE, which is what makes re-indexing structurally
  idempotent rather than merely careful about it - a second run over unchanged files updates the
  existing rows in place and cannot accumulate a second copy of anything. The duplicate-document rule
  ("a duplicate document must never appear twice") is enforced by this constraint rather than by
  application code that could be wrong.

Why mtime/size/hash are not simply duplicated onto every chunk row: a 4,000-word note is ~40 rows,
and the file-level facts would have to be written 40 times and could disagree between rows after a
partial update. A chunk is a derived artifact; the document is the thing that changes. Keeping the
derived rows dumb means the one row that decides "must I re-read this?" is the one row whose whole
job is to be that decision.

``file_hash`` is stored alongside mtime and size even though mtime and size would usually be enough.
Touching a file changes its mtime without changing its content, and on Windows an editor can rewrite a
file with an unchanged body; hashing means such a file is re-chunked once and settles, rather than
being trusted on a timestamp that lied or being re-embedded forever on a timestamp that moved for no
reason.

No foreign key between the two tables. The index is rebuilt from the filesystem, not migrated:
``document_chunks`` rows are always replaced wholesale for a path, so a dangling reference could only
exist if a write was interrupted, and the next run over that root repairs it. An FK would add a
cascade that has nothing to enforce and a constraint that has to be migrated on every schema change -
and this project has no migration system (see ``database._add_missing_sqlite_columns``).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mj.persistence.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class IndexedFile(Base):
    """One row per document the indexer has seen: what it looked like, and what came of it."""

    __tablename__ = "indexed_files"

    document_id: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)
    """Stable id for the document, derived from its resolved path (SHA-256, 32 hex chars).

    Stable across re-indexes, unlike the per-chunk row id, which is re-minted on every write - that is
    what makes the prompt markers unforgeable. This one is for naming a document: grouping its chunks,
    reporting on it, and being able to say "this document changed" without holding its path.
    """

    source_path: Mapped[str] = mapped_column(String(1024), primary_key=True)
    """Absolute, resolved path of the file: the document's identity across runs.

    Primary key rather than a surrogate id because the path *is* the identity - there is nothing else
    that survives a restart, and a surrogate key would only have to be looked up through this column
    anyway. SQLite does not enforce String lengths; the width is just so a long-path build fits.
    """

    root_path: Mapped[str] = mapped_column(String(1024), nullable=False, index=True)
    """The configured root this file was found under, so retrieval can be scoped and pruning scoped."""

    filename: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    """Just the name, for display: `wifi-notes.md` rather than a 120-character path."""
    file_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    """Lower-cased extension including the dot, e.g. ``.md``. ``.md`` and ``.markdown`` are different
    types here on purpose - it is what the indexer matched on, so it is what it reports."""

    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_mtime: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    """Seconds since the epoch, as `os.stat` reports it. A float because that is what it is."""
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    """SHA-256 of the raw bytes, lowercase hex. Empty only for a file that has never been read."""

    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunker_signature: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    """Which chunker produced the stored passages: a version plus the sizes it ran with.

    Necessary because the manifest otherwise only knows about the *file*, so changing a chunk size - or
    fixing the chunker - would leave every previously indexed file looking unchanged and its old
    passages in place forever. Comparing this alongside mtime and size means a chunker change
    re-indexes everything exactly once, and then settles. Added to the additive ALTER path in
    `DatabaseManager._add_missing_sqlite_columns` for databases created before it existed.
    """

    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    """When the current content was read and chunked. Null means "known, but never successfully read".

    A file whose read failed is recorded with this null rather than left absent, so a folder the user
    cannot read is not re-read on every single run - but it has no chunks, so it is retried as soon
    as anything about it looks different, and ``--retry-failed`` forces a re-read.
    """

    error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    """Why the last attempt failed, for the CLI to print. Never shown to the model."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    def __repr__(self) -> str:
        return f"<IndexedFile(document_id='{self.document_id}', source_path='{self.source_path}', chunks={self.chunk_count})>"


class DocumentChunkRecord(Base):
    """One passage of one document, with the vector that passage is found by."""

    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"chk_{uuid.uuid4().hex[:16]}",
    )
    """Random per-row id, re-minted on every write.

    Deliberately not the chunk's identity for change detection - ``(source_path, chunk_index)`` is -
    and deliberately unstable: `mj.documents.prompt` uses it to build delimiters, so a passage that
    contained its own closing delimiter cannot guess the id that delimiter is built from.
    """

    document_id: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    """Denormalised from the manifest so a retrieval result can name the file without a join."""

    source_path: Mapped[str] = mapped_column(String(1024), nullable=False, index=True)
    root_path: Mapped[str] = mapped_column(String(1024), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    """0-based position of this passage within its document. Part of the uniqueness key, and the
    "chunk ID / order" half of the required chunk metadata."""

    content: Mapped[str] = mapped_column(Text, nullable=False)
    """The passage text, verbatim.

    Never rewritten or "cleaned" at write time. A document is the user's own file and an answer has to
    be able to quote it; the only transformation applied is newline normalisation, which the reader
    records so a cited line number still points at the file.
    """

    char_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    """Half-open span of this passage inside the decoded document text.

    These are what make "the first and last chunks cover the file" a checkable claim rather than an
    impression, and what let two overlapping passages be recognised as overlapping at retrieval time
    so the same sentences are never shown twice.
    """

    line_start: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    """1-based inclusive line numbers, for citing a passage back to the user."""

    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    """SHA-256 of the passage text: lets a re-index notice which passages actually moved."""

    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    """The owning document's hash at the time this passage was cut, so a stale row is identifiable."""
    file_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_mtime: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    embedding: Mapped[list[float] | None] = mapped_column(JSON, nullable=True, default=None)
    """384-dim vector from the same local ONNX model the memory system uses - deliberately not a second
    model. JSON rather than a blob for the same reason `memories.embedding` is JSON: one column type,
    readable with SQL alone, and scoring already happens in Python. Null if generation failed, and a
    chunk with no vector is never retrieved - see the floor in `mj.documents.retrieval`."""

    embedding_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    """Why this passage has no vector, for the CLI to report. A missing model is not a per-file failure."""

    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    """Chunker settings and source facts (encoding, lossiness) so a re-index can tell what changed."""

    __table_args__ = (
        UniqueConstraint("source_path", "chunk_index", name="uq_document_chunks_path_index"),
        Index("ix_document_chunks_root_path_index", "root_path", "chunk_index"),
        Index("ix_document_chunks_document_id_index", "document_id", "chunk_index"),
    )

    def __repr__(self) -> str:
        return f"<DocumentChunkRecord(id='{self.id}', source_path='{self.source_path}', index={self.chunk_index})>"