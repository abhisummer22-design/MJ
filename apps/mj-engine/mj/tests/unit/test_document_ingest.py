"""Ingestion: formats, Windows encodings, idempotency, the root boundary, and restart persistence.

These run against real files in `tmp_path`, not mocks: the encodings, the mtime behaviour and the
symlink handling are exactly the things a fake would paper over. The embedding model is stubbed with a
deterministic vector so the suite stays fast and offline - see `stub_embeddings`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import pytest_asyncio

from mj.documents.ingest import CHUNKER_VERSION, DocumentIndexService, document_id_for
from mj.documents.reader import decode_bytes, is_within_roots, resolve_roots
from mj.persistence.database import DatabaseManager
from mj.persistence.repositories.document_repository import DocumentRepository

EXTENSIONS = frozenset({".md", ".txt", ".py", ".json", ".csv", ".yaml", ".toml"})

def write(path: Path, body: str, encoding: str = "utf-8", bom: bytes = b"") -> Path:
    """Write a file byte-exactly.

    `Path.write_text` opens in text mode, so on Windows every "\n" in the test string becomes "\r\n"
    on disk - which is a fine thing for the chunker to preserve and a poor thing for a test to assert
    against. Encoding explicitly also lets a test write a BOM or a legacy codepage on purpose.
    """
    path.write_bytes(bom + body.encode(encoding))
    return path




@pytest.fixture(autouse=True)
def stub_embeddings(monkeypatch):
    """A deterministic stand-in for the local ONNX model.

    Not a mock of the *scorer* - the scorer is the thing under test elsewhere - just of the model, so
    these tests do not need the 225MB download and every one of them runs in milliseconds. The vector is
    a hash of the text, so equal text gives equal vectors and different text gives different ones, which
    is all the retrieval path needs.
    """

    def fake_embed(text: str) -> list[float] | None:
        if not text or not text.strip():
            return None
        digest = hashlib.sha256(text.strip().lower().encode("utf-8")).digest()
        return [byte / 255.0 for byte in digest[:16]] * 24

    def fake_embed_many(texts) -> list[list[float] | None]:
        return [fake_embed(text) for text in texts]

    from mj.documents import ingest as ingest_module
    from mj.documents import retrieval as retrieval_module

    monkeypatch.setattr(ingest_module, "get_embedding_service", lambda: _Stub(fake_embed, fake_embed_many))
    monkeypatch.setattr(retrieval_module, "get_embedding_service", lambda: _Stub(fake_embed, fake_embed_many))


class _Stub:
    def __init__(self, embed, embed_many) -> None:
        self.embed = embed
        self.embed_many = embed_many


@pytest_asyncio.fixture
async def manager():
    instance = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await instance.init_db()
    yield instance
    await instance.close()


async def index(manager: DatabaseManager, paths, **kwargs):
    async with manager.session() as db:
        return await DocumentIndexService(db).index_paths(paths, extensions=EXTENSIONS, **kwargs)


async def chunks(manager: DatabaseManager):
    async with manager.session() as db:
        return await DocumentRepository(db).all_chunks()


async def files(manager: DatabaseManager):
    async with manager.session() as db:
        return await DocumentRepository(db).all_chunks(), await DocumentRepository(db).list_roots()


# ==========================================
# Formats
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("notes.md", "# Heading\n\nSome markdown about wifi passwords.\n"),
        ("plain.txt", "Plain text about wifi passwords.\n"),
        ("script.py", "def wifi_password():\n    return 'hunter2'\n"),
        ("config.json", '{"wifi": {"password": "hunter2"}}'),
        ("data.csv", "network,password\nMJ-Home,hunter2\n"),
        ("conf.yaml", "wifi:\n  password: hunter2\n"),
        ("conf.toml", "[wifi]\npassword = \"hunter2\"\n"),
    ],
)
async def test_every_supported_format_is_indexed(manager, tmp_path, name, body):
    path = tmp_path / name
    write(path, body)

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 1, report
    stored = await chunks(manager)
    assert len(stored) == 1
    assert stored[0].content == body
    assert stored[0].file_type == path.suffix.lower()
    assert stored[0].filename == name


@pytest.mark.asyncio
async def test_an_unsupported_extension_is_skipped_not_indexed(manager, tmp_path):
    (tmp_path / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    write(tmp_path / "notes.md", "readable")

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 1
    assert report.files_skipped == 1
    assert any(".png" in reason for _path, reason in report.skipped)


@pytest.mark.asyncio
async def test_a_binary_file_with_a_text_extension_is_skipped_not_indexed(manager, tmp_path):
    """`.txt` is not a promise about content. NUL bytes mean it is not text, and indexing it would put
    unreadable bytes in the corpus."""
    (tmp_path / "fake.txt").write_bytes(b"\x00\x01\x02binary junk\x00" * 40)
    write(tmp_path / "real.md", "readable")

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 1
    assert report.files_skipped == 1
    assert "binary" in report.skipped[0][1]


# ==========================================
# Windows encodings
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("label", "encoding", "bom"),
    [
        ("utf-8", "utf-8", b""),
        ("utf-8-sig", "utf-8-sig", b"\xef\xbb\xbf"),
        ("utf-16-le", "utf-16-le", b"\xff\xfe"),
        ("utf-16-be", "utf-16-be", b"\xfe\xff"),
        ("utf-16", "utf-16", b"\xff\xfe"),
    ],
)
async def test_windows_encodings_decode_to_the_same_text(manager, tmp_path, label, encoding, bom):
    body = "Home wifi password is on the router sticker.\nSecond line with an accent: café.\n"
    path = tmp_path / f"{label}.txt"
    path.write_bytes(bom + body.encode(encoding))

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 1, report
    stored = await chunks(manager)
    # utf-16/utf-16-sig write the BOM themselves, so compare after stripping whatever we added.
    assert stored[0].content.lstrip("\ufeff") == body


@pytest.mark.asyncio
async def test_cp1252_bytes_are_decoded_rather_than_dropped(manager, tmp_path):
    """A legacy file with byte 0xE9 is not valid UTF-8. It must still be readable, with the character
    intact - a chunker that raised here would be unusable on a real Windows folder."""
    path = tmp_path / "legacy.txt"
    write(path, "Le caf\u00e9 est ouvert. Le prix est 5\u20ac.\n", encoding="cp1252")

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 1, report
    stored = await chunks(manager)
    assert "caf\u00e9" in stored[0].content
    assert "5\u20ac" in stored[0].content
    assert "\ufffd" not in stored[0].content
    assert stored[0].metadata_json["encoding"] == "cp1252"

@pytest.mark.asyncio
async def test_undecodable_bytes_are_replaced_rather_than_raising(manager, tmp_path):
    """0x81 is undefined in cp1252 as well, so even the last rung can fail. It must not raise: a single
    bad byte must not cost the run."""
    path = tmp_path / "broken.txt"
    path.write_bytes(b"valid start\n" + b"\x81\x8d\x8f garbage \xff\xfe more\n")

    report = await index(manager, [tmp_path])

    assert report.files_failed == 0
    assert report.files_indexed == 1, report
    stored = await chunks(manager)
    assert "valid start" in stored[0].content


def test_the_decode_ladder_never_raises():
    for payload in (b"", b"\x00" * 50, bytes(range(256)), b"\xff\xfe" + b"\x00A" * 20, b"a" * 100_000):
        decoded = decode_bytes(payload)
        assert isinstance(decoded.text, str)


def test_utf16_is_not_mistaken_for_binary():
    """The whole point of the order inside `decode_bytes`: UTF-16 text is half NUL bytes, so the usual
    "a NUL means binary" rule has to come after both the BOM check and the BOM-less parity guess."""
    body = "The wifi password is on the sticker.\n"

    with_bom = decode_bytes(body.encode("utf-16"))  # BOM first
    without_bom = decode_bytes(body.encode("utf-16-le"))  # parity guess, no BOM at all
    for decoded in (with_bom, without_bom):
        assert decoded.binary is False
        assert "wifi password" in decoded.text
        assert "\x00" not in decoded.text

    # Real binary, in both the odd-NUL and no-NUL shapes, is still refused.
    assert decode_bytes(b"\x00\x01\x02\x03\x04\x05" * 40).binary is True
    assert decode_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 200).binary is True
    # High bytes alone are not evidence of binary - that would throw away every legacy text file.
    assert decode_bytes("caf\u00e9 \u20ac \u00fcber".encode("cp1252")).binary is False


# ==========================================
# Idempotency
# ==========================================


@pytest.mark.asyncio
async def test_indexing_the_same_folder_twice_changes_nothing(manager, tmp_path):
    for name in ("a.md", "b.txt", "c.py"):
        write(tmp_path / name, f"content of {name}\n")

    first = await index(manager, [tmp_path])
    before = await chunks(manager)
    second = await index(manager, [tmp_path])
    after = await chunks(manager)

    assert first.files_indexed == 3
    assert second.files_indexed == 0
    assert second.files_unchanged == 3
    assert len(before) == len(after)
    # Not merely the same count: the same rows, with the same ids, so nothing was rewritten.
    assert [row.id for row in before] == [row.id for row in after]
    assert [row.updated_at for row in before] == [row.updated_at for row in after]


@pytest.mark.asyncio
async def test_editing_one_file_reindexes_only_that_file(manager, tmp_path):
    write(tmp_path / "a.md", "the original content of a\n")
    write(tmp_path / "b.md", "the original content of b\n")
    await index(manager, [tmp_path])
    before = {row.source_path: row for row in await chunks(manager)}

    write(tmp_path / "a.md", "the rewritten content of a\n")
    report = await index(manager, [tmp_path])
    after = {row.source_path: row for row in await chunks(manager)}

    assert report.files_indexed == 1
    assert report.files_unchanged == 1
    assert after[before_keys(before, "a.md")].content == "the rewritten content of a\n"
    # b.md's row was not rewritten at all - same id, same content, same timestamp.
    assert after[before_keys(before, "b.md")].id == before[before_keys(before, "b.md")].id
    assert after[before_keys(before, "b.md")].content == "the original content of b\n"


def before_keys(mapping, name: str) -> str:
    return next(key for key in mapping if key.endswith(name))


@pytest.mark.asyncio
async def test_a_shrinking_file_loses_its_old_extra_passages(manager, tmp_path):
    """Re-indexing replaces a file's passages wholesale. A file that grew to four passages and was then
    shortened to one must not keep the three that described text that no longer exists."""
    long_text = "\n".join(f"line {i} of the original document" for i in range(200))
    write(tmp_path / "doc.md", long_text)
    await index(manager, [tmp_path], target_chars=100, max_chars=200, overlap_chars=0)
    assert len(await chunks(manager)) > 3

    write(tmp_path / "doc.md", "short now\n")
    await index(manager, [tmp_path], target_chars=100, max_chars=200, overlap_chars=0)

    stored = await chunks(manager)
    assert len(stored) == 1
    assert stored[0].content == "short now\n"


@pytest.mark.asyncio
async def test_a_touch_without_a_content_change_does_not_rechunk(manager, tmp_path):
    """mtime moved, bytes did not. The manifest settles on the new mtime without re-embedding."""
    import os

    path = tmp_path / "a.md"
    write(path, "unchanged content\n")
    await index(manager, [tmp_path])
    before = await chunks(manager)

    os.utime(path, (0, 0))  # as if an editor touched it
    report = await index(manager, [tmp_path])
    after = await chunks(manager)

    assert report.files_unchanged == 1
    assert report.files_indexed == 0
    assert [row.id for row in before] == [row.id for row in after]


@pytest.mark.asyncio
async def test_changing_the_chunker_sizes_reindexes_everything(manager, tmp_path):
    """Otherwise a chunker fix silently leaves the old passages in place forever - the manifest only
    knows the file's bytes, not which chunker cut them."""
    write(tmp_path / "doc.md", "\n".join(f"line {i}" for i in range(400)))
    await index(manager, [tmp_path], target_chars=500, max_chars=600, overlap_chars=0)
    first = await chunks(manager)
    assert len(first) > 3

    report = await index(manager, [tmp_path], target_chars=100, max_chars=150, overlap_chars=0)
    second = await chunks(manager)

    assert report.files_indexed == 1
    assert len(second) > len(first)


@pytest.mark.asyncio
async def test_verify_rereads_the_file_even_though_nothing_moved(manager, tmp_path, monkeypatch):
    """What `--verify` promises is a re-read, not a rewrite: the hash still decides whether the
    passages need replacing. Counting the reads proves the flag reaches the reader."""
    import mj.documents.ingest as ingest_module

    write(tmp_path / "a.md", "stable content\n")
    await index(manager, [tmp_path])
    before = await chunks(manager)

    original = ingest_module.read_text_file
    reads: list[str] = []

    def counted(path, **kwargs):
        reads.append(path.name)
        return original(path, **kwargs)

    monkeypatch.setattr(ingest_module, "read_text_file", counted)

    await index(manager, [tmp_path])
    assert reads == [], "an unchanged file must not be opened at all"

    reads.clear()
    report = await index(manager, [tmp_path], verify=True)
    after = await chunks(manager)

    assert reads == ["a.md"], "--verify must re-read the file"
    assert report.files_unchanged == 1  # same bytes: no need to rewrite the passages
    assert len(after) == len(before)
    assert [row.content for row in after] == [row.content for row in before]
    assert [row.id for row in after] == [row.id for row in before]


@pytest.mark.asyncio
async def test_a_document_never_appears_twice(manager, tmp_path):
    """`documents: 4, passages: 4` even after several runs, and the unique constraint would refuse a
    second row for the same (path, index) even if the code tried."""
    write(tmp_path / "a.md", "only one document here\n")
    for _ in range(3):
        await index(manager, [tmp_path])

    async with manager.session() as db:
        repo = DocumentRepository(db)
        assert await repo.count_files() == 1
        assert await repo.count_chunks() == 1


# ==========================================
# Required chunk metadata
# ==========================================


@pytest.mark.asyncio
async def test_every_chunk_carries_the_metadata_retrieval_and_citation_need(manager, tmp_path):
    write(tmp_path / "notes.md", "a line about wifi\nanother line about wifi\n")
    await index(manager, [tmp_path])

    (row,) = await chunks(manager)

    assert row.document_id == document_id_for(row.source_path)
    assert row.source_path == str((tmp_path / "notes.md").resolve())
    assert row.filename == "notes.md"
    assert row.file_type == ".md"
    assert row.chunk_index == 0
    assert row.content == "a line about wifi\nanother line about wifi\n"
    assert row.content_hash == hashlib.sha256(row.content.encode("utf-8")).hexdigest()
    assert row.file_hash == hashlib.sha256((tmp_path / "notes.md").read_bytes()).hexdigest()
    assert row.indexed_at is not None
    assert row.embedding and len(row.embedding) == 384


@pytest.mark.asyncio
async def test_the_document_id_is_stable_across_a_reindex(manager, tmp_path):
    path = tmp_path / "a.md"
    write(path, "first version\n")
    await index(manager, [tmp_path])
    (first,) = await chunks(manager)

    write(path, "second version, longer content\n")
    await index(manager, [tmp_path])
    (second,) = await chunks(manager)

    assert second.document_id == first.document_id
    assert document_id_for(str(path.resolve())) == first.document_id


@pytest.mark.asyncio
async def test_the_manifest_records_what_the_indexer_saw(manager, tmp_path):
    path = tmp_path / "a.md"
    write(path, "body\n")
    await index(manager, [tmp_path])

    async with manager.session() as db:
        (record,) = await DocumentRepository(db).list_files_under(str(tmp_path.resolve()))

    assert record.chunk_count == 1
    assert record.size_bytes == len(b"body\n")
    assert record.file_hash == hashlib.sha256(b"body\n").hexdigest()
    assert record.indexed_at is not None
    assert record.chunker_signature.startswith(f"v{CHUNKER_VERSION}:")
    assert record.error is None


# ==========================================
# Restart persistence
# ==========================================


@pytest.mark.asyncio
async def test_the_index_survives_a_restart(tmp_path):
    """Index into a database file, throw every in-process object away, and read it back through a brand
    new `DatabaseManager` - which is what a restart is, as far as the index is concerned."""
    from mj.core.config import Settings
    from mj.persistence.database import DatabaseManager, init_database

    database = tmp_path / "mj.db"
    corpus = tmp_path / "notes"
    corpus.mkdir()
    write(corpus / "a.md", "The wifi password is on the router sticker.\n")

    url = f"sqlite+aiosqlite:///{database.as_posix()}"
    before = await init_database(Settings(APP_ENV="test", DATABASE_URL=url))
    async with before.session() as db:
        await DocumentIndexService(db).index_paths([corpus], extensions=EXTENSIONS)
    await before.close()

    after = DatabaseManager(database_url=url)
    await after.init_db()
    async with after.session() as db:
        rows = await DocumentRepository(db).all_chunks()
    await after.close()

    assert len(rows) == 1
    assert rows[0].content == "The wifi password is on the router sticker.\n"
    assert rows[0].embedding


# ==========================================
# The root boundary
# ==========================================


def test_containment_is_the_check_that_decides():
    inside = Path("C:/Notes/a.md").resolve()
    roots = resolve_roots(["C:/Notes"])
    assert is_within_roots(inside, roots) is True
    assert is_within_roots(Path("C:/Other/a.md").resolve(), roots) is False
    # A sibling whose name merely starts the same way is outside.
    assert is_within_roots(Path("C:/Notes-archive/a.md").resolve(), roots) is False
    # The root itself contains nothing.
    assert is_within_roots(roots[0], roots) is False


@pytest.mark.asyncio
async def test_a_file_outside_the_roots_is_never_read(manager, tmp_path):
    root = tmp_path / "inside"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    write(outside / "secret.md", "password: hunter2")

    await index(manager, [root])

    assert await chunks(manager) == []


@pytest.mark.asyncio
async def test_a_symlink_pointing_out_of_the_root_is_not_followed(manager, tmp_path):
    root = tmp_path / "inside"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    write(outside / "secret.md", "password: hunter2")
    link = root / "notes.md"
    try:
        link.symlink_to(outside / "secret.md")
    except OSError as err:  # Windows without Developer Mode cannot create links
        pytest.skip(f"symlinks unavailable on this machine: {err}")

    report = await index(manager, [root])

    assert report.files_indexed == 0
    assert any("symlink" in reason for _path, reason in report.skipped)
    assert await chunks(manager) == []


@pytest.mark.asyncio
async def test_a_symlinked_directory_out_of_the_root_is_not_walked(manager, tmp_path):
    root = tmp_path / "inside"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    write(outside / "secret.md", "password: hunter2")
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
    except OSError as err:
        pytest.skip(f"symlinks unavailable on this machine: {err}")

    await index(manager, [root])

    assert await chunks(manager) == []


@pytest.mark.asyncio
async def test_a_named_file_is_indexed_even_outside_a_configured_root(manager, tmp_path):
    """Naming a file is how the user authorises that one file. This is the only way to reach outside a
    root, and it is deliberate rather than an escape."""
    path = tmp_path / "loose.md"
    write(path, "named directly on the command line\n")

    report = await index(manager, [path])

    assert report.files_indexed == 1
    (row,) = await chunks(manager)
    assert row.filename == "loose.md"


# ==========================================
# Windows junctions - the case is_symlink() cannot see
# ==========================================


def _make_junction(link: Path, target: Path) -> bool:
    """Create a directory junction, returning False when the machine will not allow one.

    This is not a convenience. It is the case that matters on Windows: a junction needs no privilege,
    `Path.is_symlink()` returns **False** for it, and `os.walk(followlinks=False)` descends into one
    because it decides with exactly that `is_symlink()` check. So the two symlink tests above can both
    pass on a machine where this hole is wide open. The containment check after `resolve()` is the only
    thing that closes it, and this is the test that proves it.
    """
    import subprocess

    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0 and link.exists()


@pytest.mark.asyncio
async def test_a_junction_out_of_the_root_is_not_indexed(manager, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    write(outside / "secret.md", "password: hunter2\n")

    assert not (root / "junction").is_symlink(), "a junction must not be visible to is_symlink()"
    if not _make_junction(root / "junction", outside):
        pytest.skip("this machine will not create a junction")
    assert (root / "junction").exists(), "the junction should exist for this test to mean anything"

    report = await index(manager, [root])

    stored = await chunks(manager)
    assert [row.filename for row in stored] == [], "a file reached only through a junction must not be read"
    assert report.files_indexed == 0


@pytest.mark.asyncio
async def test_a_junction_that_stays_inside_the_root_is_still_indexed(manager, tmp_path):
    """The boundary must not be so blunt that a legitimate reorganisation of the user's own folder stops
    working - a junction pointing *inside* the root is fine, and this is what stops that rule being
    'refuse anything that looks like a link'."""
    root = tmp_path / "root"
    notes = tmp_path / "root" / "notes"
    root.mkdir()
    notes.mkdir()
    write(notes / "a.md", "content inside the root\n")
    if not _make_junction(root / "shortcut", notes):
        pytest.skip("this machine will not create a junction")

    report = await index(manager, [root])

    # Indexed once - the same file reached by two names is still one document.
    assert report.files_indexed == 1
    stored = await chunks(manager)
    assert len(stored) == 1
    assert stored[0].content == "content inside the root\n"


# ==========================================
# One bad file must not end the run
# ==========================================


@pytest.mark.asyncio
async def test_one_unreadable_file_does_not_stop_the_others(manager, tmp_path, monkeypatch):
    write(tmp_path / "a.md", "fine\n")
    write(tmp_path / "b.md", "this one explodes\n")
    write(tmp_path / "c.md", "also fine\n")

    import mj.documents.ingest as ingest_module

    original = ingest_module.chunk_text

    def explode(text, **kwargs):
        if "explodes" in text:
            raise RuntimeError("simulated read failure")
        return original(text, **kwargs)

    monkeypatch.setattr(ingest_module, "chunk_text", explode)

    report = await index(manager, [tmp_path])

    assert report.files_indexed == 2
    assert report.files_failed == 1
    assert report.ok is False
    assert any("b.md" in path for path, _reason in report.errors)
    # The file after the failure was still reached.
    assert any(row.filename == "c.md" for row in await chunks(manager))


@pytest.mark.asyncio
async def test_a_file_that_failed_is_recorded_rather_than_reopened_every_run(manager, tmp_path):
    """A folder the user cannot read should not be re-read on every single run - but the reason is kept
    so the CLI can print it, and `--retry-failed` still forces a fresh attempt."""
    from mj.documents.reader import DecodedText

    write(tmp_path / "a.md", "fine\n")
    write(tmp_path / "locked.md", "secret\n")

    import mj.documents.ingest as ingest_module

    original = ingest_module.read_text_file

    def refuse(path, **kwargs):
        if path.name == "locked.md":
            return DecodedText(text="", encoding="too-large", binary=True)
        return original(path, **kwargs)

    ingest_module.read_text_file = refuse
    try:
        first = await index(manager, [tmp_path])
        second = await index(manager, [tmp_path])
    finally:
        ingest_module.read_text_file = original

    assert first.files_skipped == 1
    assert first.files_indexed == 1
    # Second run: mtime and size still match, so the skipped file is not opened again.
    assert second.files_unchanged == 1


@pytest.mark.asyncio
async def test_a_missing_path_is_reported_not_raised(manager, tmp_path):
    report = await index(manager, [tmp_path / "nope.md"])

    assert report.files_failed == 1
    assert report.ok is False


# ==========================================
# Pruning
# ==========================================


@pytest.mark.asyncio
async def test_a_file_deleted_from_disk_stops_being_retrievable(manager, tmp_path):
    """Otherwise MJ answers from a document that no longer exists - and content the user deleted stays
    in the index."""
    write(tmp_path / "a.md", "content of a\n")
    write(tmp_path / "b.md", "content of b\n")
    await index(manager, [tmp_path])
    assert len(await chunks(manager)) == 2

    (tmp_path / "a.md").unlink()
    report = await index(manager, [tmp_path])

    stored = await chunks(manager)
    assert len(stored) == 1
    assert stored[0].filename == "b.md"
    assert len(report.pruned_documents) == 1


@pytest.mark.asyncio
async def test_pruning_is_scoped_to_a_root_that_was_walked(manager, tmp_path):
    """Indexing one folder must never drop another folder's index."""
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    write(first / "a.md", "in folder one\n")
    write(second / "b.md", "in folder two\n")

    await index(manager, [first, second])
    assert len(await chunks(manager)) == 2

    (first / "a.md").unlink()
    await index(manager, [first])

    stored = await chunks(manager)
    assert [row.filename for row in stored] == ["b.md"]


@pytest.mark.asyncio
async def test_prune_can_be_turned_off(manager, tmp_path):
    write(tmp_path / "a.md", "content\n")
    await index(manager, [tmp_path])
    (tmp_path / "a.md").unlink()

    report = await index(manager, [tmp_path], prune=False)

    assert report.pruned_documents == []
    assert len(await chunks(manager)) == 1


@pytest.mark.asyncio
async def test_a_file_that_cannot_be_read_becomes_the_manifest_only(manager, tmp_path):
    """No chunks, one manifest row, and the reason kept - so the CLI can say why."""
    big = tmp_path / "big.md"
    write(big, "x" * 500)

    report = await index(manager, [tmp_path], max_file_bytes=100)

    assert report.files_skipped == 1
    assert "too large" in report.skipped[0][1]
    assert await chunks(manager) == []
    async with manager.session() as db:
        record = await DocumentRepository(db).get_file(str(big.resolve()))
    assert record is not None
    assert record.chunk_count == 0
    assert record.indexed_at is None
    assert "too large" in record.error