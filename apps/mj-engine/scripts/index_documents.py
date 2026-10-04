r"""Index files and folders from disk so MJ can quote them, and check that it can.

Run from the repo root, on the machine that runs MJ (it reads .env from the working directory, like the
engine, and writes to the same data/mj.db):

    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py index notes.md
    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py index C:\Users\me\Notes
    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py index ~/docs ~/notes.md
    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py index . --verbose
    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py search "wifi password"
    uv run --package mj-engine python apps/mj-engine/scripts/index_documents.py stats

`index` takes files and folders mixed, and a folder is indexed recursively. It is safe to run again at
any time: an unchanged file is not even opened, and a changed one replaces its own passages rather than
adding to them. Formats are plain text only (.md, .txt, .py, .json, .csv, .yaml, .toml and friends);
PDF and DOCX are reported as skipped, because this project has no parser for them and guessing would
put unreadable text in the index. Anything that cannot be read - a locked file, a bad byte, a folder
you do not have access to - is reported and the run continues.

This writes to the live database. It never reads conversation history, never touches memories, and has
nothing to do with `clear chat`, which only clears conversation messages.

Exit status: 0 if every file that could be indexed was, 1 if any failed.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.documents.ingest import DocumentIndexService
from mj.documents.retrieval import DocumentRetriever
from mj.persistence.database import init_database

logger = get_logger("scripts.index_documents")

DEFAULT_EXTENSIONS = (
    ".md,.markdown,.txt,.py,.pyi,.json,.yaml,.yml,.toml,.csv,.tsv,.ini,.cfg,.conf,.log,.rst,"
    ".js,.jsx,.mjs,.ts,.tsx,.html,.htm,.css,.sql,.sh,.ps1,.xml,.srt,.vtt"
)
"""The same set as `Settings.DOCUMENT_EXTENSIONS`' default, restated so the script works even if the
installed default ever changes. `--extensions` overrides both."""


def _extensions(settings: Settings, override: str | None) -> frozenset[str]:
    raw = override if override is not None else (settings.DOCUMENT_EXTENSIONS or DEFAULT_EXTENSIONS)
    parts = {part.strip().lower() for part in str(raw).split(",") if part.strip()}
    return frozenset(part if part.startswith(".") else f".{part}" for part in parts)


def _show_passage(passage: object, *, show_text: bool) -> None:
    where = f"{passage.filename}  lines {passage.line_start}-{passage.line_end}"  # type: ignore[attr-defined]
    print(f"  score {passage.score:.4f}  {where}")  # type: ignore[attr-defined]
    if show_text:
        text = str(passage.content).rstrip()  # type: ignore[attr-defined]
        for line in text.splitlines() or [""]:
            print(f"      | {line}")


async def command_index(args: argparse.Namespace, settings: Settings) -> int:
    paths: list[str] = list(args.paths)
    if not paths:
        roots = settings.document_root_paths
        if not roots:
            print("Nothing to index: no path given and DOCUMENT_ROOTS is empty.")
            print("Pass a file or a folder, or set DOCUMENT_ROOTS in .env.")
            return 1
        paths = [str(root) for root in roots]
        print(f"No path given; using DOCUMENT_ROOTS ({len(paths)} root(s)).")

    manager = await init_database(settings)
    try:
        async with manager.session() as db:
            service = DocumentIndexService(db)
            report = await service.index_paths(
                paths,
                extensions=_extensions(settings, args.extensions),
                max_file_bytes=settings.DOCUMENT_MAX_FILE_BYTES,
                target_chars=settings.DOCUMENT_CHUNK_CHARS,
                max_chars=args.max_chars or settings.DOCUMENT_CHUNK_MAX_CHARS,
                overlap_chars=settings.DOCUMENT_CHUNK_OVERLAP_CHARS,
                retry_failed=args.retry_failed,
                verify=args.verify,
                prune=not args.no_prune,
                progress=(lambda line: print(line, flush=True)) if args.verbose else None,
            )
            after_chunks = await service.repository.count_chunks()

        print()
        for root in report.roots:
            print(f"  root: {root}")
        if report.pruned_documents:
            print(f"  pruned {len(report.pruned_documents)} document(s) no longer on disk:")
            for path in report.pruned_documents:
                print(f"    - {path}")
        if report.errors:
            print(f"\n  {len(report.errors)} file(s) could not be indexed:")
            for path, reason in report.errors[: args.max_errors]:
                print(f"    ! {path}: {reason}")
            if len(report.errors) > args.max_errors:
                print(f"    ... and {len(report.errors) - args.max_errors} more")
        if report.skipped and args.verbose:
            print(f"\n  {len(report.skipped)} file(s) skipped:")
            for path, reason in report.skipped[: args.max_errors]:
                print(f"    - {path}: {reason}")
            if len(report.skipped) > args.max_errors:
                print(f"    ... and {len(report.skipped) - args.max_errors} more")
        if report.unembeddable_chunks:
            print(
                f"\n  {report.unembeddable_chunks} passage(s) were stored WITHOUT a vector and will never "
                "be retrieved.\n  The local embedding model was unavailable; run this again once it can load."
            )

        print(f"\n{report.summary()}")
        print(f"index now holds {after_chunks} passage(s)")
        if report.chunks_before != after_chunks:
            print(f"  (was {report.chunks_before})")
        return 0 if report.ok else 1
    finally:
        await manager.close()


async def command_search(args: argparse.Namespace, settings: Settings) -> int:
    manager = await init_database(settings)
    try:
        async with manager.session() as db:
            # The whole index, deliberately: this command is how a user finds out what they have
            # indexed, and it is run from a terminal by the person who put it there. Chat-time
            # retrieval is the path that has to state a boundary, and it does - see
            # `DocumentRetriever`. Asking the whole index here is also how a passage under a root the
            # setting no longer lists gets noticed, rather than disappearing.
            retriever = DocumentRetriever(db, root_paths=None)
            if not await retriever.has_index():
                print("The index is empty. Run `index` on a file or folder first.")
                return 1
            passages = await retriever.retrieve(
                args.query,
                top_k=args.limit,
                min_similarity=args.min_similarity,
                max_passage_chars=settings.DOCUMENT_MAX_PASSAGE_CHARS,
                max_total_chars=settings.DOCUMENT_MAX_PASSAGE_TOTAL_CHARS,
            )
    finally:
        await manager.close()

    print(f'query: "{args.query}"   floor: {args.min_similarity}   top {args.limit}')
    if not passages:
        # The expected outcome for a query nothing in the corpus answers, and worth saying plainly
        # rather than printing an empty list that looks like a bug.
        print("  no passage cleared the similarity floor, so MJ would answer without document context")
        return 0
    for number, passage in enumerate(passages, start=1):
        print(f"\n{number}. {passage.source_path}")
        _show_passage(passage, show_text=args.show_text)
    print(f"\n{len(passages)} passage(s) cleared the floor")
    return 0


async def command_stats(args: argparse.Namespace, settings: Settings) -> int:
    manager = await init_database(settings)
    try:
        async with manager.session() as db:
            info = await DocumentIndexService(db).repository.stats()
    finally:
        await manager.close()

    print(f"database: {settings.DATABASE_URL}")
    print(f"roots indexed: {len(info['roots'])}")
    for root in info["roots"]:
        print(f"  - {root}")
    print(f"documents: {info['files']}")
    print(f"passages:   {info['chunks']}")
    print(f"configured roots (DOCUMENT_ROOTS): {len(settings.document_root_paths)}")
    for root in settings.document_root_paths:
        print(f"  - {root}")
    print(f"RAG enabled: {settings.DOCUMENT_RAG_ENABLED}")
    print(f"floor: {settings.DOCUMENT_MIN_SIMILARITY}   top_k: {settings.DOCUMENT_TOP_K}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Index files and folders from disk so MJ can quote them (local files only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    index = sub.add_parser("index", help="index a file, or a folder recursively")
    index.add_argument("paths", nargs="*", help="files and/or folders; folders are walked recursively")
    index.add_argument("--extensions", help="comma-separated extensions to read, each starting with a dot")
    index.add_argument("--max-chars", type=int, help="override the per-passage character ceiling")
    index.add_argument("--verify", action="store_true", help="re-read every file even if mtime and size match")
    index.add_argument("--retry-failed", action="store_true", help="re-read files whose last attempt failed")
    index.add_argument("--no-prune", action="store_true", help="keep index entries for files deleted from disk")
    index.add_argument("--verbose", action="store_true", help="print one line per file")
    index.add_argument("--max-errors", type=int, default=25, help="how many failures to list (default 25)")

    search = sub.add_parser("search", help="run retrieval from the terminal and print what it found")
    search.add_argument("query", help="the question to look up")
    search.add_argument("--limit", type=int, default=3, help="how many passages (default 3)")
    search.add_argument("--min-similarity", type=float, default=None, help="override the similarity floor")
    search.add_argument("--show-text", action="store_true", help="print the passage text, not just where it is")

    stats = sub.add_parser("stats", help="what is in the index")
    stats.add_argument("--extensions", help="unused; accepted so the same flags work everywhere")

    return parser


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.command == "index":
        return await command_index(args, settings)
    if args.command == "search":
        if args.min_similarity is None:
            args.min_similarity = settings.DOCUMENT_MIN_SIMILARITY
        return await command_search(args, settings)
    return await command_stats(args, settings)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # Files on a Windows machine are not always UTF-8, and their contents include Hindi and
        # symbols. Progress must also appear while a slow embedding pass runs.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    return asyncio.run(run(_parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())