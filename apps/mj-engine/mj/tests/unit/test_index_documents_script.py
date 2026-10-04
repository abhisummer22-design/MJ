"""The `index_documents.py` command: what it accepts, what it reports, and what it returns.

Structured like `test_check_tool_calling_script.py`: the script is imported and its functions called
directly, with the database pointed at a temporary file, so nothing here writes to the live `data/mj.db`.
The embedding model is stubbed for the same reason the other document tests stub it - speed and no
download.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pytest
import pytest_asyncio

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import index_documents as cli

from mj.core.config import Settings
from mj.persistence.database import DatabaseManager

EXTENSIONS = "md,txt,py,json,csv"


@pytest.fixture(autouse=True)
def stub_model(monkeypatch):
    import mj.documents.ingest as ingest_module
    import mj.documents.retrieval as retrieval_module

    class Stub:
        def embed(self, text: str) -> list[float] | None:
            if not text or not text.strip():
                return None
            joined = text.lower()
            return [1.0 if topic in joined else 0.0 for topic in ("wifi", "password", "revenue", "port")]

        def embed_many(self, texts):
            return [self.embed(text) for text in texts]

    monkeypatch.setattr(ingest_module, "get_embedding_service", Stub)
    monkeypatch.setattr(retrieval_module, "get_embedding_service", Stub)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    """Every `get_settings()` in this test resolves to an in-memory database and our own extensions."""
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        DOCUMENT_EXTENSIONS=EXTENSIONS,
        DOCUMENT_ROOTS="",
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return settings


def parse(*argv: str) -> argparse.Namespace:
    return cli._parser().parse_args(list(argv))


# ==========================================
# Argument parsing
# ==========================================


def test_index_takes_files_and_folders_together():
    args = parse("index", "notes.md", "C:/docs", "other.txt")
    assert args.command == "index"
    assert args.paths == ["notes.md", "C:/docs", "other.txt"]


def test_the_documented_flags_all_parse():
    args = parse(
        "index",
        "folder",
        "--extensions",
        ".md,.txt",
        "--max-chars",
        "900",
        "--verify",
        "--retry-failed",
        "--no-prune",
        "--verbose",
        "--max-errors",
        "3",
    )
    assert args.extensions == ".md,.txt"
    assert args.max_chars == 900
    assert args.verify is True
    assert args.retry_failed is True
    assert args.no_prune is True
    assert args.verbose is True
    assert args.max_errors == 3


def test_search_and_stats_parse():
    search = parse("search", "wifi password", "--limit", "5", "--min-similarity", "0.5", "--show-text")
    assert search.query == "wifi password"
    assert search.limit == 5
    assert search.min_similarity == 0.5
    assert search.show_text is True
    assert parse("stats").command == "stats"


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        parse()


def test_the_extension_default_matches_the_settings_default():
    """Restated in the script so it works even if the installed default changes; they must agree."""
    assert cli._extensions(Settings(APP_ENV="test"), None) == Settings(APP_ENV="test").document_extension_set


def test_extensions_are_normalised_whatever_the_separator_style():
    from_settings = cli._extensions(Settings(APP_ENV="test", DOCUMENT_EXTENSIONS="MD, .Txt ,"), None)
    assert from_settings == frozenset({".md", ".txt"})


# ==========================================
# Indexing
# ==========================================


@pytest_asyncio.fixture
async def database(tmp_path, monkeypatch):
    """A real database file per test, with `init_database` pointed at it.

    `DatabaseManager.get_db_manager` is a process-wide singleton, so it is patched rather than replaced:
    the commands under test go through `init_database`, which is exactly the path the real CLI takes,
    and this keeps the test from ever reaching `data/mj.db`.
    """
    import mj.persistence.database as database_module

    url = f"sqlite+aiosqlite:///{(tmp_path / 'mj.db').as_posix()}"
    opened: list[DatabaseManager] = []

    def factory():
        instance = DatabaseManager(database_url=url)
        opened.append(instance)
        return instance

    monkeypatch.setattr(database_module, "get_db_manager", lambda settings=None: factory())
    yield url
    for instance in opened:
        await instance.close()


@pytest.mark.asyncio
async def test_index_walks_a_folder_recursively_and_reports_what_it_did(database, tmp_path, capsys):
    root = tmp_path / "docs"
    (root / "sub").mkdir(parents=True)
    (root / "a.md").write_bytes(b"# A\n\nwifi password on the router\n")
    (root / "sub" / "b.txt").write_bytes(b"revenue by region\n")
    (root / "ignored.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    code = await cli.command_index(parse("index", str(root), "--verbose"), cli.get_settings())

    out = capsys.readouterr().out
    assert code == 0, out
    assert "2 indexed" in out
    assert "1 skipped" in out
    assert "a.md" in out and "b.txt" in out  # recursive: the one in sub/ was reached
    assert "indexed" in out and "unchanged" in out and "failed" in out


@pytest.mark.asyncio
async def test_a_failing_file_makes_the_exit_status_one_but_the_run_finishes(database, tmp_path, capsys):
    """One bad file must not cost the run: the others are still indexed, and the failure is reported
    both in the exit status and in words."""
    root = tmp_path / "docs"
    root.mkdir()
    (root / "good.md").write_bytes(b"# Good\n\nwifi password\n")
    (root / "bad.md").write_bytes(b"# Bad\n\nboom\n")

    import mj.documents.ingest as ingest_module

    original = ingest_module.chunk_text

    def explode(text, **kwargs):
        if "boom" in text:
            raise RuntimeError("simulated chunker failure")
        return original(text, **kwargs)

    ingest_module.chunk_text = explode
    try:
        code = await cli.command_index(parse("index", str(root)), cli.get_settings())
    finally:
        ingest_module.chunk_text = original

    out = capsys.readouterr().out
    assert code == 1, "a file that failed must be reported in the exit status"
    assert "1 indexed" in out
    assert "1 failed" in out
    assert "bad.md" in out and "simulated chunker failure" in out


@pytest.mark.asyncio
async def test_indexing_with_no_path_and_no_roots_says_so(database, capsys):
    code = await cli.command_index(parse("index"), cli.get_settings())

    out = capsys.readouterr().out
    assert code == 1
    assert "DOCUMENT_ROOTS is empty" in out


# ==========================================
# Search and stats
# ==========================================


@pytest.mark.asyncio
async def test_search_prints_where_each_passage_came_from(database, tmp_path, capsys):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "network.md").write_bytes(b"# Network\n\nThe wifi password is on the router sticker.\n")
    await cli.command_index(parse("index", str(root)), cli.get_settings())
    capsys.readouterr()

    args = parse("search", "wifi password", "--show-text")
    args.min_similarity = 0.30
    code = await cli.command_search(args, cli.get_settings())

    out = capsys.readouterr().out
    assert code == 0
    assert "network.md" in out
    assert "score" in out
    assert "sticker" in out


@pytest.mark.asyncio
async def test_search_on_an_empty_index_says_so(database, capsys):
    args = parse("search", "anything")
    args.min_similarity = 0.30
    code = await cli.command_search(args, cli.get_settings())

    assert code == 1
    assert "index is empty" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_stats_reports_documents_passages_and_the_floor(database, tmp_path, capsys):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_bytes(b"# A\n\nwifi password\n")
    await cli.command_index(parse("index", str(root)), cli.get_settings())
    capsys.readouterr()

    code = await cli.command_stats(parse("stats"), cli.get_settings())

    out = capsys.readouterr().out
    assert code == 0
    assert "documents: 1" in out
    assert "passages:   1" in out
    assert "floor: 0.3" in out


@pytest.mark.asyncio
async def test_search_says_plainly_when_nothing_cleared_the_floor(database, tmp_path, capsys):
    """The expected outcome for an unrelated question, and worth printing rather than showing as an
    empty list that looks like a bug."""
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_bytes(b"# A\n\nwifi password on the router\n")
    await cli.command_index(parse("index", str(root)), cli.get_settings())
    capsys.readouterr()

    args = parse("search", "what is the capital of Peru")
    args.min_similarity = 0.30
    code = await cli.command_search(args, cli.get_settings())

    out = capsys.readouterr().out
    assert code == 0, "an empty result is not a failure"
    assert "no passage cleared the similarity floor" in out


# ==========================================
# The script must not touch the other two stores
# ==========================================


def test_the_script_never_clears_chat_or_memories():
    """`clear chat` clears conversation messages. An index command that touched memories or messages
    would make the two look related when they are not."""
    import inspect

    source = inspect.getsource(cli)
    for forbidden in ("clear_session_messages", "append_message", "MemoryManager", "MemoryService"):
        assert forbidden not in source, f"the index command must not reach {forbidden}"


def test_pruning_lives_in_the_service_and_only_for_roots_that_were_walked():
    """The one deletion the index performs is its own, and it is not reachable from the command line."""
    import inspect

    from mj.documents.ingest import DocumentIndexService

    prune = inspect.getsource(DocumentIndexService._prune_missing)
    assert "delete_file_record" in prune
    assert "walked_roots" in inspect.getsource(DocumentIndexService.index_paths)
    # And it removes index rows only - never conversation messages or memories.
    for foreign in ("Message", "Memor", "Conversation"):
        assert foreign not in prune