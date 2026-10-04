"""Building the document index: walk a root, read what changed, chunk it, embed it, store it.

**Idempotency is the point.** Running the index command twice over the same folder must leave the
index exactly as it was. Three things together get that, and each covers a different failure:

* ``(source_path, chunk_index)`` is UNIQUE, so even a bug in the change detection cannot produce two
  copies of a passage - the database refuses the second one.
* A file whose mtime and size both match its manifest row is skipped without being opened. This is
  what makes a re-run cheap rather than merely correct.
* When mtime or size has moved, the file *is* read and hashed, and only a genuine content change
  re-chunks it. Touching a file, or an editor rewriting it with an unchanged body, settles after one
  pass instead of re-embedding the file on every run forever.

**One bad file must not end the run.** Every per-file step is inside its own `try`, and a failure is
recorded against that file and the walk carries on. A folder of 2,000 files with one unreadable
hand-off file should index 1,999, not zero.

**The roots are a hard boundary.** `walk_root` will not descend into a symlinked directory and will not
yield a symlinked file, and then `is_within_roots` re-checks every candidate against the resolved
roots immediately before the read. `resolve()` follows symlinks *and* Windows junctions - the latter
invisibly to `islink()` - so containment is what decides.

**Nothing is deleted to index something.** Re-indexing a changed file replaces its own rows inside one
transaction; if the write cannot finish, the previous version is still there. Pruning only ever
removes rows for files that are *gone from disk* under a root that was actually walked, and it is
reported by path.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.logging import get_logger
from mj.documents.chunking import DEFAULT_MAX_CHARS, DEFAULT_OVERLAP_CHARS, DEFAULT_TARGET_CHARS, chunk_text
from mj.documents.reader import (
    is_within_roots,
    read_text_file,
    resolve_roots,
    walk_root,
)
from mj.memory.embeddings import get_embedding_service
from mj.persistence.models.document_chunk import utc_now
from mj.persistence.repositories.document_repository import DocumentRepository

logger = get_logger("mj.documents.ingest")

ProgressCallback = Callable[[str], None]

CHUNKER_VERSION = 1
"""Bumped when the chunker's *output* changes for the same input and settings.

Without it, changing a chunk size or fixing a boundary bug would leave every already-indexed file
looking unchanged - the manifest only knows the file's bytes, not which chunker cut them - and the old
passages would stay in the index and keep being retrieved. Comparing this string makes such a change
re-index everything once and then settle.
"""


def chunker_signature(target_chars: int, max_chars: int, overlap_chars: int) -> str:
    """A short string that changes whenever the chunker's behaviour or sizes change."""
    return f"v{CHUNKER_VERSION}:{target_chars}/{max_chars}/{overlap_chars}"


def document_id_for(source_path: str) -> str:
    """A stable id for a document, derived from its resolved path.

    Path-derived rather than random so that it survives a re-index, a restore from backup, and a
    database copied to another machine - which is what lets "this document changed" be a comparison
    rather than a guess. Lower-cased so a case-insensitive path does not produce two ids on Windows.
    """
    return hashlib.sha256(source_path.casefold().encode("utf-8")).hexdigest()[:32]


@dataclass
class IndexReport:
    """What one index run did, in the numbers the CLI prints."""

    roots: list[str] = field(default_factory=list)
    files_seen: int = 0
    files_indexed: int = 0
    files_unchanged: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    chunks_written: int = 0
    chunks_before: int = 0
    pruned_documents: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    unembeddable_chunks: int = 0
    """Passages stored without a vector because the local model was unavailable. They stay in the
    index and are simply never retrieved; the run says so rather than pretending it was complete."""

    @property
    def ok(self) -> bool:
        """Whether every file that could be indexed was."""
        return self.files_failed == 0

    def summary(self) -> str:
        return (
            f"{self.files_indexed} indexed, {self.files_unchanged} unchanged, "
            f"{self.files_skipped} skipped, {self.files_failed} failed "
            f"({self.files_seen} files, {self.chunks_written} chunks written)"
        )


@dataclass
class FileOutcome:
    """What happened to one file, and what the CLI prints on its line."""

    status: str  # indexed | unchanged | skipped | failed
    path: str
    detail: str = ""
    missing_vectors: int = 0
    chunk_count: int = 0


class DocumentIndexService:
    """Reads files off disk and keeps `document_chunks` in step with them."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repository = DocumentRepository(db)

    async def index_paths(
        self,
        paths: Sequence[str | Path],
        *,
        extensions: frozenset[str] | set[str] | None = None,
        max_file_bytes: int | None = None,
        target_chars: int = DEFAULT_TARGET_CHARS,
        max_chars: int = DEFAULT_MAX_CHARS,
        overlap_chars: int = DEFAULT_OVERLAP_CHARS,
        retry_failed: bool = False,
        verify: bool = False,
        prune: bool = True,
        progress: ProgressCallback | None = None,
    ) -> IndexReport:
        """Index a mix of files and folders. A file path is indexed as itself; a folder is walked.

        Both forms land here on purpose: `index <file>` and `index <folder>` are the same operation,
        and a file the user names explicitly is the one case where a file that has just been moved or
        renamed should still be indexed.
        """
        extensions = extensions or frozenset()
        report = IndexReport()
        files: list[tuple[Path, Path]] = []  # (root, file), both resolved
        walked_roots: list[Path] = []
        seen_paths: set[str] = set()

        def collect(root: Path, path: Path) -> None:
            """Take one file, resolving it and skipping a repeat.

            Resolving here rather than at read time is what makes `source_path` canonical: the same file
            reached through a junction, or named twice on the command line, arrives as one path and is
            read once. The manifest key and the stored `source_path` are therefore both canonical, so a
            document cannot end up with two rows because the user reorganised their folder.
            """
            try:
                resolved = path.resolve()
            except OSError:
                return
            key = str(resolved).casefold() if os.name == "nt" else str(resolved)
            if key in seen_paths:
                report.files_skipped += 1
                report.skipped.append((str(path), "the same file was already listed under another path"))
                return
            seen_paths.add(key)
            files.append((root, resolved))

        for raw in paths:
            candidate = Path(raw).expanduser()
            try:
                resolved = candidate.resolve()
            except OSError:
                report.files_failed += 1
                report.errors.append((str(raw), "the path could not be resolved"))
                continue
            if resolved.is_dir():
                roots = resolve_roots([resolved])
                walked_roots.extend(roots)
                report.roots.extend(str(root) for root in roots)
                for walked in walk_root(roots[0], extensions):
                    if walked.skip_reason:
                        report.files_skipped += 1
                        report.skipped.append((str(walked.path), walked.skip_reason))
                    else:
                        collect(roots[0], walked.path)
            elif resolved.is_file():
                # An explicitly named file is its own root: it is inside the scope the user asked for
                # by naming it, and this is the only way to index one file from outside a root.
                root = resolved.parent
                walked_roots.append(root)
                report.roots.append(str(root))
                if resolved.suffix.lower() in extensions:
                    collect(root, resolved)
                else:
                    report.files_skipped += 1
                    report.skipped.append(
                        (str(resolved), f"extension {resolved.suffix or '(none)'} not indexed")
                    )
            else:
                report.files_failed += 1
                report.errors.append((str(raw), "no such file or folder"))

        report.chunks_before = await self.repository.count_chunks()

        for root, path in files:
            report.files_seen += 1
            try:
                outcome = await self._index_one(
                    root=root,
                    path=path,
                    roots=[root],
                    max_file_bytes=max_file_bytes,
                    target_chars=target_chars,
                    max_chars=max_chars,
                    overlap_chars=overlap_chars,
                    retry_failed=retry_failed,
                    verify=verify,
                )
            except Exception as exc:
                logger.exception("Failed to index %s", path)
                report.files_failed += 1
                report.errors.append((str(path), f"{type(exc).__name__}: {exc}"))
                if progress is not None:
                    progress(f"  failed    {path}  ({type(exc).__name__}: {exc})")
                continue

            if progress is not None:
                progress(f"  {outcome.status:<9} {outcome.path}" + (f"  ({outcome.detail})" if outcome.detail else ""))

            if outcome.status == "failed":
                report.files_failed += 1
            elif outcome.status == "skipped":
                report.files_skipped += 1
                report.skipped.append((outcome.path, outcome.detail or "skipped"))
            elif outcome.status == "unchanged":
                report.files_unchanged += 1
            else:
                report.files_indexed += 1
                report.chunks_written += outcome.chunk_count
                report.unembeddable_chunks += outcome.missing_vectors

        if prune:
            for root in walked_roots:
                removed = await self._prune_missing(root)
                if removed:
                    report.pruned_documents.extend(removed)

        return report

    # ------------------------------------------------------------------ internals

    async def _embed(self, texts: Sequence[str]) -> list[list[float] | None]:
        """Run the (blocking) local model off the event loop, as `MemoryService._embed` does.

        Indexing runs from the CLI, but the same service backs the retrieval path, and ONNX inference
        on the event loop would stall every concurrent chat and WebSocket for its duration.
        """
        if not texts:
            return []
        return await asyncio.to_thread(get_embedding_service().embed_many, list(texts))

    async def _index_one(
        self,
        *,
        root: Path,
        path: Path,
        roots: Sequence[Path],
        max_file_bytes: int | None,
        target_chars: int,
        max_chars: int,
        overlap_chars: int,
        retry_failed: bool,
        verify: bool,
    ) -> FileOutcome:
        """Index one file, or say why not."""
        # The boundary, re-checked here rather than trusted from the walk. Two checks exist so that
        # neither the walk nor this one is the only thing between a root and the rest of the disk.
        if not is_within_roots(path, roots):
            return FileOutcome("skipped", str(path), "outside the configured roots")

        stat = path.stat()
        size = stat.st_size
        mtime = stat.st_mtime
        signature = chunker_signature(target_chars, max_chars, overlap_chars)

        existing = await self.repository.get_file(str(path))
        if (
            existing is not None
            and not verify
            and not retry_failed
            and existing.indexed_at is not None
            and existing.chunker_signature == signature
            and existing.size_bytes == size
            and abs(existing.file_mtime - mtime) < 1e-6
        ):
            return FileOutcome("unchanged", str(path))

        decoded = read_text_file(path, max_bytes=max_file_bytes)
        if decoded.binary or decoded.encoding == "too-large":
            reason = "too large" if decoded.encoding == "too-large" else "binary, not text"
            await self.repository.upsert_file(
                source_path=str(path),
                root_path=str(root),
                size_bytes=size,
                file_mtime=mtime,
                file_hash="",
                chunk_count=0,
                indexed_at=None,
                error=reason,
                chunker_signature=signature,
            )
            return FileOutcome("skipped", str(path), reason)

        raw = path.read_bytes()
        file_hash = hashlib.sha256(raw).hexdigest()

        if (
            existing is not None
            and existing.indexed_at is not None
            and existing.file_hash == file_hash
            and existing.chunk_count > 0
            and existing.chunker_signature == signature
        ):
            # Same bytes and same chunker as the last successful index: the mtime moved (a touch, or an
            # editor's save) but the content did not. Record the new mtime and leave the chunks alone.
            await self.repository.upsert_file(
                source_path=str(path),
                root_path=str(root),
                size_bytes=size,
                file_mtime=mtime,
                file_hash=file_hash,
                chunk_count=existing.chunk_count,
                indexed_at=existing.indexed_at,
                error=None,
                chunker_signature=signature,
            )
            return FileOutcome("unchanged", str(path))

        chunks = chunk_text(
            decoded.text,
            target_chars=target_chars,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
        vectors = await self._embed([chunk.content for chunk in chunks])

        # Denormalised onto every chunk so a retrieval result can name the document without a join,
        # and so the required metadata (document id, path, filename, type, order, hash, timestamp)
        # is on the searchable row itself rather than only on the manifest.
        document_id = document_id_for(str(path))
        filename = path.name
        file_type = path.suffix.lower()

        payload: list[dict[str, object]] = []
        missing_vectors = 0
        for chunk, vector in zip(chunks, vectors, strict=True):
            if vector is None:
                missing_vectors += 1
            payload.append(
                {
                    "document_id": document_id,
                    "filename": filename,
                    "file_type": file_type,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "char_start": chunk.char_start,
                    "char_end": chunk.char_end,
                    "line_start": chunk.line_start,
                    "line_end": chunk.line_end,
                    "content_hash": chunk.content_hash,
                    "embedding": vector,
                    "embedding_error": None if vector is not None else "the local model returned no vector",
                    "metadata_json": {
                        "encoding": decoded.encoding,
                        "lossy": decoded.lossy,
                        "document_chars": len(decoded.text),
                        "chunker_signature": signature,
                    },
                }
            )

        await self.repository.replace_chunks(
            source_path=str(path),
            root_path=str(root),
            size_bytes=size,
            file_mtime=mtime,
            file_hash=file_hash,
            chunks=payload,
        )
        await self.repository.upsert_file(
            source_path=str(path),
            root_path=str(root),
            size_bytes=size,
            file_mtime=mtime,
            file_hash=file_hash,
            chunk_count=len(payload),
            indexed_at=utc_now(),
            error=None,
            chunker_signature=signature,
        )
        if missing_vectors:
            logger.warning(
                "%d passage(s) of %s were stored without a vector; they will not be retrievable. %s",
                missing_vectors,
                path,
                "The local embedding model was unavailable.",
            )
        return FileOutcome("indexed", str(path), missing_vectors=missing_vectors, chunk_count=len(payload))

    async def _prune_missing(self, root: Path) -> list[str]:
        """Forget documents under `root` that are no longer on disk. Returns the paths removed.

        Scoped to a root that was actually walked in this run, so indexing one folder can never drop
        another folder's index. Content the user deleted on disk must stop being retrievable; leaving
        it in the index would mean the assistant answers from a document that no longer exists.
        """
        removed: list[str] = []
        for record in await self.repository.list_files_under(str(root)):
            if Path(record.source_path).exists():
                continue
            await self.repository.delete_file_record(record.source_path)
            removed.append(record.source_path)
        return removed