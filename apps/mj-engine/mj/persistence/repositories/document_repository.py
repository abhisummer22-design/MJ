"""Repository for the on-disk document index (`indexed_files` + `document_chunks`).

The write path here is deliberately replace-per-file rather than upsert-per-chunk. When a file
changes, the honest thing is that every passage of the old version is gone: they described bytes
that no longer exist, and leaving them behind would let the index answer a question from a
document the user has since edited. So a re-index deletes that path's rows and writes the new ones in
one transaction - if it cannot finish, the old rows are still there, because the delete rolls back
with the inserts.

Reads take no locks and no transaction beyond the caller's. SQLite here is a single local file with
one writer; `init_db` already sets a 30 s busy timeout.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mj.persistence.models.document_chunk import DocumentChunkRecord, IndexedFile, utc_now


def _source_path_prefixes(root_paths: Sequence[str | Path] | None) -> list[str]:
    """Every path prefix a document inside one of `root_paths` must start with.

    The trailing separator is what makes this correct rather than merely plausible: without it,
    `C:\\Notes` is also a prefix of `C:\\Notes-archive\\anything.md`, so a sibling folder that shares a
    name with a root would be pulled into scope. With it, a row matches only if the separator follows
    the root, and `is_within_roots` decides the rest.

    Both separators are emitted on Windows because `source_path` is `str(Path(...))` and is therefore
    backslashed, but a row written by an older indexer or a path typed with forward slashes is not.
    `autoescape=True` on the comparison is what keeps a folder called `my_notes` from being read as the
    LIKE pattern `my_notes`, where `_` matches any character.
    """
    if not root_paths:
        return []
    separators = ("\\", "/") if os.name == "nt" else (os.sep,)
    prefixes: list[str] = []
    for root in root_paths:
        text = str(root).rstrip("\\/")
        if not text:
            continue
        for separator in separators:
            candidate = text + separator
            if candidate not in prefixes:
                prefixes.append(candidate)
    return prefixes


class DocumentRepository:
    """CRUD for the document index."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ manifest

    async def get_file(self, source_path: str) -> IndexedFile | None:
        stmt = select(IndexedFile).where(IndexedFile.source_path == source_path)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_file(
        self,
        *,
        source_path: str,
        root_path: str,
        size_bytes: int,
        file_mtime: float,
        file_hash: str,
        chunk_count: int,
        indexed_at: datetime | None,
        error: str | None = None,
        chunker_signature: str = "",
    ) -> IndexedFile:
        """Record what the indexer saw for one file, creating or updating the single manifest row."""
        record = await self.get_file(source_path)
        if record is None:
            record = IndexedFile(source_path=source_path)
            self.db.add(record)
        record.root_path = root_path
        record.size_bytes = size_bytes
        record.file_mtime = file_mtime
        record.file_hash = file_hash
        record.chunk_count = chunk_count
        record.chunker_signature = chunker_signature
        record.indexed_at = indexed_at
        record.error = error
        record.updated_at = utc_now()
        await self.db.flush()
        return record

    async def list_files_under(self, root_path: str) -> list[IndexedFile]:
        """Every file the index knows about under one root - the set pruning compares against disk."""
        stmt = select(IndexedFile).where(IndexedFile.root_path == root_path).order_by(IndexedFile.source_path)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_roots(self) -> list[str]:
        stmt = select(IndexedFile.root_path).distinct().order_by(IndexedFile.root_path)
        result = await self.db.execute(stmt)
        return [row[0] for row in result.fetchall()]

    async def has_any_files(self) -> bool:
        """Whether the index holds anything at all, so a turn can skip retrieval with one cheap read.

        This is the query on the request path. An unindexed MJ must not pay a full corpus scan per
        message to discover there is nothing to find.
        """
        stmt = select(func.count()).select_from(IndexedFile).limit(1)
        result = await self.db.execute(stmt)
        return int(result.scalar_one() or 0) > 0

    async def delete_file_record(self, source_path: str) -> int:
        """Forget a file entirely: its manifest row and every chunk row for that path."""
        chunks = await self.db.execute(
            delete(DocumentChunkRecord).where(DocumentChunkRecord.source_path == source_path)
        )
        rows = await self.db.execute(delete(IndexedFile).where(IndexedFile.source_path == source_path))
        await self.db.flush()
        return (rows.rowcount or 0) + (chunks.rowcount or 0)

    # -------------------------------------------------------------------- chunks

    async def replace_chunks(
        self,
        *,
        source_path: str,
        root_path: str,
        size_bytes: int,
        file_mtime: float,
        file_hash: str,
        chunks: list[dict[str, Any]],
    ) -> list[DocumentChunkRecord]:
        """Swap in a file's new passages, dropping every row that belonged to its previous version.

        New ids are minted for each passage. That is deliberate and is what makes the prompt markers
        unforgeable: a passage that contained its own closing marker could not guess the id that
        marker is built from.
        """
        await self.db.execute(delete(DocumentChunkRecord).where(DocumentChunkRecord.source_path == source_path))
        records: list[DocumentChunkRecord] = []
        for chunk in chunks:
            record = DocumentChunkRecord(
                document_id=chunk.get("document_id", ""),
                filename=chunk.get("filename", ""),
                file_type=chunk.get("file_type", ""),
                source_path=source_path,
                root_path=root_path,
                chunk_index=int(chunk["chunk_index"]),
                content=chunk["content"],
                char_start=int(chunk["char_start"]),
                char_end=int(chunk["char_end"]),
                line_start=int(chunk["line_start"]),
                line_end=int(chunk["line_end"]),
                content_hash=chunk.get("content_hash", ""),
                file_hash=file_hash,
                size_bytes=size_bytes,
                file_mtime=file_mtime,
                embedding=chunk.get("embedding"),
                embedding_error=chunk.get("embedding_error"),
                metadata_json=chunk.get("metadata_json") or {},
            )
            self.db.add(record)
            records.append(record)
        await self.db.flush()
        return records

    async def all_chunks(
        self,
        *,
        root_paths: Sequence[str | Path] | None = None,
        root_path: str | None = None,
        limit: int | None = None,
    ) -> list[DocumentChunkRecord]:
        """Stored passages, optionally narrowed to a set of roots.

        The whole corpus is scored in Python (see `mj.documents.retrieval`), so this is the hot read and
        it is deliberately a single query with no per-row round trip.

        **`root_paths` narrows the candidates; it does not decide the boundary.** What it returns is a
        *superset* of the passages inside those roots - the rows a `LIKE` on the canonical
        `source_path` cannot rule out - and the caller decides which of them are actually inside.
        A narrowing that could drop an in-scope row would be a second boundary to keep in step with
        the first, which is how the boundary this replaces came to mean nothing; a narrowing that can
        only ever return too much has no such failure mode.

        It is a prefix on `source_path` and not on `root_path` because the stored root is not a reliable
        stand-in for the configured one. `root_path` records the folder an index run walked, which is
        the *parent* of a file the user named individually and whatever root was configured when the
        file was first indexed. Narrow on it and a file indexed under `C:\\Notes` stays invisible the
        day the user widens the setting to `C:\\`, with no misconfiguration anywhere to point at.
        `source_path` is the document's own resolved path, so containment in a root is a fact about
        the row rather than about how it was written.
        """
        stmt = select(DocumentChunkRecord).order_by(DocumentChunkRecord.source_path, DocumentChunkRecord.chunk_index)
        if root_path:
            stmt = stmt.where(DocumentChunkRecord.root_path == root_path)
        prefixes = _source_path_prefixes(root_paths)
        if prefixes:
            stmt = stmt.where(
                or_(
                    *(
                        DocumentChunkRecord.source_path.startswith(prefix, autoescape=True)
                        for prefix in prefixes
                    )
                )
            )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def count_chunks(self, *, root_path: str | None = None) -> int:
        stmt = select(func.count()).select_from(DocumentChunkRecord)
        if root_path:
            stmt = stmt.where(DocumentChunkRecord.root_path == root_path)
        result = await self.db.execute(stmt)
        return int(result.scalar_one() or 0)

    async def count_files(self, *, root_path: str | None = None) -> int:
        stmt = select(func.count()).select_from(IndexedFile)
        if root_path:
            stmt = stmt.where(IndexedFile.root_path == root_path)
        result = await self.db.execute(stmt)
        return int(result.scalar_one() or 0)

    async def stats(self) -> dict[str, Any]:
        """Counts for the CLI, in one pass each."""
        now = datetime.now(UTC)
        return {
            "files": await self.count_files(),
            "chunks": await self.count_chunks(),
            "roots": await self.list_roots(),
            "indexed_at": now.isoformat(timespec="seconds"),
        }