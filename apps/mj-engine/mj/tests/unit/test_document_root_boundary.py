"""The document root boundary, and the setting that turns RAG on, proven through the real paths.

Two defects lived here.

**RAG was inert.** `DOCUMENT_ROOTS` had no line in `.env.example`, mentioned no document setting at
all, and defaulted to empty - so `run_turn_documents` returned `DOCUMENTS_NOT_CONFIGURED` on every
turn of a fresh install and never touched the retriever. Every end-to-end result anyone had seen came
from a test that pushed `DOCUMENT_ROOTS` into the process environment by hand. So the first two tests
here write a real `.env` file and load it the way the engine does, and a third asserts the line exists
in `.env.example` - the file a user actually reads.

**The root boundary did not exist.** `run_turn_documents` built `DocumentRetriever(db)` with no scope
and `all_chunks(root_path=None)` filtered nothing, so `DOCUMENT_ROOTS` was an on/off switch wearing a
boundary's clothes: with one folder configured, MJ still answered from `H:\\MJ\\docs\\HANDOVER.md`.
The indexer has always been scoped (`walk_root` plus the containment re-check before the read); the
read side was not.

**Why these tests are written against the real thing.** A boundary is exactly the kind of thing that
passes a synthetic test and is absent from the running app, so nothing here calls an internal helper
with a hand-built object:

* the setting is loaded from a real `.env` on disk by the real `Settings`, with the working directory
  moved to a temporary one - `Settings.model_config` resolves `env_file=".env"` against the process
  working directory, so a test that sets `os.environ["DOCUMENT_ROOTS"]` is not testing the code a user
  runs;
* retrieval is driven through `run_turn_documents`, whose signature
  (`{"text", "db", "settings"}`) is itself pinned by `test_document_prompt_injection.py` so it cannot
  grow a channel;
* the `/chat` tests go through `create_app()` and a real `POST /chat`, with only the model boundary
  faked, which is the shape `test_chat.py` already uses.

**The embedding model is a designed stub**, for the same reason and with the same trade as
`test_document_retrieval.py`: a vector space where a query about a topic really does point at that
topic, so "this passage must be found" means something. The real model's behaviour is not what is
under test here, and `mj/documents/retrieval.py` records where that was measured instead.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from mj.ai.base import AIResponse
from mj.core.config import Settings
from mj.documents.ingest import DocumentIndexService
from mj.documents.reader import is_within_roots
from mj.documents.retrieval import DocumentRetriever
from mj.documents.turn import run_turn_documents
from mj.main import create_app
from mj.persistence.database import DatabaseManager, close_database
from mj.persistence.repositories.document_repository import (
    DocumentRepository,
    _source_path_prefixes,
)

EXTENSIONS = frozenset({".md", ".txt"})

INSIDE = "The offline detector is trained on 437 synthetic samples."
"""The one fact the inside document knows. Only a grounded answer can contain it."""

OUTSIDE = "The retrofit was authorised on 6 March and signed off by the board."
"""The one fact the outside document knows. It must never appear in an answer."""


def stub_vector(text: str) -> list[float] | None:
    """The one embedding this file's tests use: two axes, "synthetic" and "retrofit".

    Named at module level rather than hidden inside the fixture because a test that writes a row into
    the index has to embed it too - and with a vector from a different model the score is meaningless
    and the row is dropped on the floor instead of on the boundary, which makes the test pass for the
    wrong reason.
    """
    if not text or not text.strip():
        return None
    return [1.0 if "synthetic" in text.lower() else 0.0, 1.0 if "retrofit" in text.lower() else 0.0]


@pytest.fixture(autouse=True)
def fresh_database_singleton():
    """Drop the process-wide `DatabaseManager` so `/chat` builds one from *this* test's settings.

    `mj.persistence.database.get_db_manager` memoises a single manager for the whole process and
    ignores the settings it is handed once one exists, so whichever test in the session touches the
    database first decides where every later `/chat` reads from - and this file's `/chat` tests
    deliberately use a database file of their own, which a stale manager would not be pointing at.
    That global is pre-existing and out of scope here; autouse rather than requested by name,
    because without it the `/chat` assertions here pass or fail depending on which tests ran first.
    """
    asyncio.run(close_database())
    yield
    asyncio.run(close_database())


@pytest.fixture(autouse=True)
def stub_model(monkeypatch):
    class Stub:
        def embed(self, text: str) -> list[float] | None:
            return stub_vector(text)

        def embed_many(self, texts):
            return [self.embed(text) for text in texts]

    import mj.documents.ingest as ingest_module
    import mj.documents.retrieval as retrieval_module

    monkeypatch.setattr(ingest_module, "get_embedding_service", Stub)
    monkeypatch.setattr(retrieval_module, "get_embedding_service", Stub)


@pytest_asyncio.fixture
async def manager():
    instance = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await instance.init_db()
    yield instance
    await instance.close()


@pytest.fixture
def corpus(tmp_path):
    """Two folders, one of which the user will name and one of which they will not.

    `inside` and `outside` are siblings under `tmp_path`, so `inside-evil` would be the classic
    prefix-match hole; the names here are deliberately plain so the boundary is what is being tested.
    """
    inside = tmp_path / "inside"
    outside = tmp_path / "outside"
    inside.mkdir()
    outside.mkdir()
    (inside / "lab-notes.md").write_text(f"# Lab notes\n\n{INSIDE}\n", encoding="utf-8")
    (outside / "board-minutes.md").write_text(f"# Board minutes\n\n{OUTSIDE}\n", encoding="utf-8")
    return inside, outside


async def index(manager: DatabaseManager, *paths: Path) -> None:
    async with manager.session() as db:
        await DocumentIndexService(db).index_paths(list(paths), extensions=EXTENSIONS)


def settings_for(roots: str, database_url: str = "sqlite+aiosqlite:///:memory:") -> Settings:
    return Settings(APP_ENV="test", DATABASE_URL=database_url, DOCUMENT_ROOTS=roots)


# ==========================================
# 1. The setting, loaded from a real .env file
# ==========================================


def test_rag_turns_on_from_a_real_env_file_loaded_the_way_the_engine_loads_it(tmp_path, monkeypatch):
    """`DOCUMENT_ROOTS` in a `.env` on disk reaches `settings`. Not an injected environment variable.

    `Settings.model_config` sets `env_file=".env"`, which pydantic-settings resolves against the
    *process working directory* - the known hermeticity bug, where the same code reads a different
    `.env` depending on where it was started. The only faithful way to test this is to move the working
    directory, write the file, and construct `Settings()` with no arguments at all, exactly as
    `mj.main` does.
    """
    workdir = tmp_path / "install"
    workdir.mkdir()
    (workdir / ".env").write_text(
        "\n".join(
            [
                "APP_ENV=production",
                "AI_BASE_URL=http://127.0.0.1:11434/v1",
                "AI_MODEL=qwen3:14b",
                f"DATABASE_URL=sqlite+aiosqlite:///{(workdir / 'mj.db').as_posix()}",
                f"DOCUMENT_ROOTS={workdir / 'notes'}",
                "DOCUMENT_RAG_ENABLED=true",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(workdir)
    # A stray ambient value must not be what makes this pass.
    monkeypatch.delenv("DOCUMENT_ROOTS", raising=False)

    settings = Settings()

    assert settings.DOCUMENT_ROOTS == str(workdir / "notes")
    assert settings.DOCUMENT_RAG_ENABLED is True
    assert settings.document_root_paths == [(workdir / "notes").resolve()]


def test_an_env_file_naming_several_roots_keeps_them_all(tmp_path, monkeypatch):
    """Multi-root support survives; it is not collapsed to one path."""
    workdir = tmp_path / "install"
    workdir.mkdir()
    (workdir / ".env").write_text(
        "APP_ENV=production\n"
        f"DOCUMENT_ROOTS={tmp_path / 'one'},{tmp_path / 'two'}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(workdir)

    settings = Settings()

    assert settings.document_root_paths == [(tmp_path / "one").resolve(), (tmp_path / "two").resolve()]


def test_the_env_file_shipped_to_users_documents_the_roots():
    """`.env.example` is the only place a user is told this setting exists.

    Read from the repository rather than from a constant, so deleting or renaming the line fails here.
    """
    example = Path(__file__).resolve().parents[5] / ".env.example"
    text = example.read_text(encoding="utf-8")

    assert "DOCUMENT_ROOTS" in text, "the setting that turns RAG on is not in .env.example"
    assert "index_documents.py" in text, "the line does not say how to build the index"
    # The other document settings a user would otherwise have to read the source for.
    for setting in ("DOCUMENT_RAG_ENABLED", "DOCUMENT_EXTENSIONS", "DOCUMENT_MIN_SIMILARITY"):
        assert setting in text, f"{setting} is undocumented in .env.example"


# ==========================================
# 2. The boundary, both directions
# ==========================================


@pytest.mark.asyncio
async def test_a_document_inside_a_configured_root_is_retrieved(manager, corpus):
    inside, _outside = corpus
    await index(manager, inside)

    async with manager.session() as db:
        outcome, items = await run_turn_documents(
            text="how many synthetic samples?", db=db, settings=settings_for(str(inside))
        )

    assert outcome.status == "DOCUMENTS_FOUND"
    assert [item["filename"] for item in items] == ["lab-notes.md"]
    assert INSIDE in items[0]["content"]


@pytest.mark.asyncio
async def test_a_document_outside_every_configured_root_is_not_retrievable(manager, corpus):
    """The defect. One folder configured, a document in another, and MJ answered from it anyway.

    Both documents are indexed, so the index holds both - this is not "nothing was indexed". Only the
    root scoping can keep the second one out, and before the fix the retriever was constructed with no
    scope at all.
    """
    inside, outside = corpus
    await index(manager, inside, outside)

    async with manager.session() as db:
        from mj.persistence.repositories.document_repository import DocumentRepository

        stored = await DocumentRepository(db).all_chunks()
        assert len({record.source_path.split(os.sep)[-2] for record in stored}) == 2, (
            "both documents must be in the index for this test to mean anything"
        )

        outside_only = await run_turn_documents(
            text="when was the retrofit authorised?", db=db, settings=settings_for(str(inside))
        )
        both = await run_turn_documents(
            text="when was the retrofit authorised?",
            db=db,
            settings=settings_for(f"{inside},{outside}"),
        )

    assert outside_only[0].status == "DOCUMENTS_NONE"
    assert outside_only[1] == []
    assert outside_only[0].chars == 0

    # The other direction: the moment the folder is configured, the same passage is reachable. Without
    # this the test above would also pass on a retriever that simply never returns anything.
    assert both[0].status == "DOCUMENTS_FOUND"
    assert OUTSIDE in both[1][0]["content"]


@pytest.mark.asyncio
async def test_a_sibling_folder_whose_name_starts_with_a_root_is_outside_it(manager, tmp_path):
    """`C:\\notes-evil` is not inside `C:\\notes`. The classic prefix-match hole, closed on purpose."""
    root = tmp_path / "notes"
    sibling = tmp_path / "notes-evil"
    root.mkdir()
    sibling.mkdir()
    (root / "inside.md").write_text(f"# inside\n\n{INSIDE}\n", encoding="utf-8")
    (sibling / "outside.md").write_text(f"# outside\n\n{OUTSIDE}\n", encoding="utf-8")
    await index(manager, root, sibling)

    async with manager.session() as db:
        _outcome, items = await run_turn_documents(
            text="how many synthetic samples?", db=db, settings=settings_for(str(root))
        )

    assert {item["filename"] for item in items} == {"inside.md"}


@pytest.mark.asyncio
async def test_widening_a_root_after_indexing_still_reaches_what_was_there(manager, tmp_path):
    """The narrowing must not be a second boundary that can disagree with the first.

    `all_chunks` narrows candidates by a prefix on `source_path`. If it narrowed on the stored
    `root_path` instead, a file indexed while the setting pointed at `notes` would stay invisible the
    day the user widened the setting to the parent - a false negative with no misconfiguration
    anywhere to point at. This is the test that would catch that regression.
    """
    parent = tmp_path / "vault"
    nested = parent / "notes"
    nested.mkdir(parents=True)
    (nested / "lab-notes.md").write_text(f"# Lab notes\n\n{INSIDE}\n", encoding="utf-8")
    await index(manager, nested)

    async with manager.session() as db:
        narrow = await run_turn_documents(text="synthetic samples?", db=db, settings=settings_for(str(nested)))
        wide = await run_turn_documents(text="synthetic samples?", db=db, settings=settings_for(str(parent)))

    assert narrow[0].status == "DOCUMENTS_FOUND"
    assert wide[0].status == "DOCUMENTS_FOUND"


@pytest.mark.asyncio
async def test_empty_roots_retrieve_nothing_rather_than_everything(manager, corpus):
    """Empty means off. An empty list is not a wildcard, and it is not the same as `None`.

    `None` is a deliberate request for the whole index - the CLI's `search` asks for it, because it is
    how a user finds out what is in there. `[]` is a boundary with nothing in it.
    """
    inside, outside = corpus
    await index(manager, inside, outside)

    async with manager.session() as db:
        bounded = DocumentRetriever(db, root_paths=[])
        unbounded = DocumentRetriever(db, root_paths=None)

    assert bounded.roots == [] and bounded.unbounded is False
    assert unbounded.unbounded is True

    async with manager.session() as db:
        assert await DocumentRetriever(db, root_paths=[]).retrieve("synthetic samples?") == []
        whole_index = await DocumentRetriever(db, root_paths=None).retrieve(
            "synthetic samples?", min_similarity=0.30
        )

    assert whole_index, "'None' means the whole index, so it must still find something"


@pytest.mark.asyncio
async def test_the_turn_helper_still_reports_not_configured_when_there_are_no_roots(manager, corpus):
    """Unchanged: an unconfigured MJ says so, rather than answering as if the index were empty."""
    inside, _outside = corpus
    await index(manager, inside)

    async with manager.session() as db:
        outcome, items = await run_turn_documents(text="synthetic samples?", db=db, settings=settings_for(""))

    assert outcome.status == "DOCUMENTS_NOT_CONFIGURED"
    assert items == []


@pytest.mark.asyncio
async def test_a_root_that_cannot_be_read_is_reported_and_does_not_take_the_turn_down(
    manager, corpus, caplog
):
    """Visible, and survivable: the usable root still answers."""
    inside, _outside = corpus
    await index(manager, inside)
    missing = corpus[0].parent / "unplugged-drive" / "notes"

    with caplog.at_level("WARNING", logger="mj.documents.turn"):
        async with manager.session() as db:
            outcome, items = await run_turn_documents(
                text="how many synthetic samples?",
                db=db,
                settings=settings_for(f"{missing},{inside}"),
            )

    assert outcome.status == "DOCUMENTS_FOUND"
    assert items and INSIDE in items[0]["content"]
    assert str(missing) in caplog.text, "an unreadable root was silently ignored"


@pytest.mark.asyncio
async def test_the_load_time_narrowing_cannot_change_the_answer(manager, corpus, monkeypatch):
    """The other half of the design, as a test rather than as a comment.

    `all_chunks` narrows the candidate query by a prefix on `source_path`, and
    `DocumentRetriever.in_scope` decides. If the narrowing were a second boundary, the two could
    disagree - which is how `DOCUMENT_ROOTS` came to mean nothing in the first place. The claim that
    they cannot is that the narrowing only ever removes rows `in_scope` would have refused anyway, so
    switching it off must not change a single retrieval result. It is switched off here by emptying the
    prefix helper, and the results are compared.

    Also asserted directly: the narrowed query dropped rows, and every row it dropped was outside the
    root. A narrowing that dropped nothing would pass the equivalence half while not being a narrowing.
    """
    inside, outside = corpus
    third = corpus[0].parent / "third"
    third.mkdir()
    (third / "more.md").write_text(f"# more\n\n{INSIDE}\n", encoding="utf-8")
    await index(manager, inside, outside, third)

    async with manager.session() as db:
        narrowed = await DocumentRepository(db).all_chunks(root_paths=[inside])
        everything = await DocumentRepository(db).all_chunks()
        baseline = await DocumentRetriever(db, root_paths=[inside]).retrieve(
            "how many synthetic samples?", min_similarity=0.30
        )

    dropped = {record.source_path for record in everything} - {record.source_path for record in narrowed}
    assert dropped, "the narrowing removed nothing, so this test is not testing a narrowing"
    assert all(not is_within_roots(Path(path), [inside.resolve()]) for path in dropped), (
        f"the narrowing dropped an in-scope row: {dropped}"
    )

    import mj.persistence.repositories.document_repository as repository_module

    monkeypatch.setattr(repository_module, "_source_path_prefixes", lambda roots: [])
    async with manager.session() as db:
        unnarrowed_result = await DocumentRetriever(db, root_paths=[inside]).retrieve(
            "how many synthetic samples?", min_similarity=0.30
        )

    assert [p.source_path for p in unnarrowed_result] == [p.source_path for p in baseline]
    assert [p.score for p in unnarrowed_result] == [p.score for p in baseline]


@pytest.mark.asyncio
async def test_a_stored_path_that_resolves_out_of_the_root_is_refused(manager, tmp_path):
    """The one case the query's prefix narrowing cannot decide, so the containment check has to.

    `all_chunks` narrows candidates with a text prefix on `source_path`, which is why it is written to
    over-approximate: a row whose stored path *reads* as being under the root is still loaded, and
    `DocumentRetriever.in_scope` is what refuses it once the path has been resolved. `C:\\notes\\..\\
    secret.md` is that row - its text is under the root, its real location is not.

    Such a row cannot be written by `DocumentIndexService`, which stores `str(path.resolve())`. It is
    here because the index is a database file: a restore from backup, or a row written by an older
    build, is a normal way to end up holding one, and "the indexer would not have done that" is not a
    boundary. Written through `DocumentRepository.replace_chunks` - the production write API - rather
    than by patching the retriever.
    """
    from mj.persistence.repositories.document_repository import DocumentRepository

    root = tmp_path / "notes"
    root.mkdir()
    (root / "real.md").write_text(f"# real\n\n{INSIDE}\n", encoding="utf-8")
    await index(manager, root)

    # Written the way the walk would have written it, but with the path text the walk does not produce.
    # Both rows, because `has_index()` counts the manifest: a chunk with no `IndexedFile` row is
    # invisible to retrieval for a reason that has nothing to do with the boundary.
    escaping = f"{root}{os.sep}..{os.sep}leaked.md"
    body = f"# leaked\n\n{INSIDE}\n"
    vector = stub_vector(body)
    async with manager.session() as db:
        repository = DocumentRepository(db)
        await repository.upsert_file(
            source_path=escaping,
            root_path=str(root),
            size_bytes=len(body),
            file_mtime=0.0,
            file_hash="leaked-hash",
            chunk_count=1,
            indexed_at=None,
            error=None,
            chunker_signature="v1:1200/1800/200",
        )
        await repository.replace_chunks(
            source_path=escaping,
            root_path=str(root),
            size_bytes=1,
            file_mtime=0.0,
            file_hash="leaked",
            chunks=[
                {
                    "document_id": "leaked",
                    "filename": "leaked.md",
                    "file_type": ".md",
                    "chunk_index": 0,
                    "content": f"# leaked\n\n{INSIDE}\n",
                    "char_start": 0,
                    "char_end": len(INSIDE) + 9,
                    "line_start": 1,
                    "line_end": 3,
                    "content_hash": "leaked",
                    "embedding": vector,
                }
            ],
        )
        # Both preconditions this test depends on, asserted rather than assumed: the text is under the
        # root, and the resolved path is not.
        assert is_within_roots(Path(escaping), [root.resolve()]) is False
        prefixes = _source_path_prefixes([root.resolve()])
        assert any(escaping.startswith(prefix) for prefix in prefixes)

        outcome, items = await run_turn_documents(
            text="how many synthetic samples?", db=db, settings=settings_for(str(root))
        )

    assert outcome.status == "DOCUMENTS_FOUND"
    assert "leaked.md" not in {item["filename"] for item in items}, (
        "a stored path that resolves outside the root was retrieved: "
        f"{[item['source_path'] for item in items]}"
    )
    assert [item["filename"] for item in items] == ["real.md"], (
        "the in-root document is the only thing that may be returned"
    )


# ==========================================
# 3. Through the real POST /chat
# ==========================================


def _chat_app(tmp_path, roots: Path):
    """The real app, wired to a real database file on disk and the real document settings.

    A file rather than `:memory:` because the index has to be written by one component and read by
    another: the request path opens its own session from `DATABASE_URL`, so an in-memory database
    created by a test fixture would be a *different* database to the one the route sees.
    """
    db_path = tmp_path / "chat.db"
    settings = Settings(
        APP_NAME="MJ-Doc-Boundary",
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        AI_BASE_URL="http://ai.local/v1",
        AI_MODEL="qwen3:14b",
        DOCUMENT_ROOTS=str(roots),
    )
    return create_app(settings=settings), settings.DATABASE_URL


async def _index_into_chat_db(database_url: str, *paths: Path) -> None:
    manager = DatabaseManager(database_url=database_url)
    await manager.init_db()
    try:
        async with manager.session() as db:
            await DocumentIndexService(db).index_paths(list(paths), extensions=EXTENSIONS)
    finally:
        await manager.close()


def test_post_chat_puts_a_retrieved_passage_in_the_prompt_and_keeps_the_outside_one_out(tmp_path, corpus):
    """The whole chain, through the route a user's message actually arrives on.

    Only the model boundary is faked, so the assertion that matters is on what was *sent to the model*:
    the passage from the configured root is in the request, and nothing from the other folder is.

    This does **not** claim the answer is grounded - the model is a stub, so "the reply contains the
    right number" would only be asserting that the stub returns what the stub was told to return. The
    grounded answer is the manual run through a real engine and a real model recorded in the report;
    what is pinned here is the half that a test can pin, which is that retrieval fed the model and that
    the excluded document did not.
    """
    inside, outside = corpus
    app, database_url = _chat_app(tmp_path, inside)
    asyncio.run(_index_into_chat_db(database_url, inside, outside))

    with patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", new_callable=AsyncMock
    ) as mock_generate:
        captured: list[str] = []

        async def capture(request):
            captured.extend(message.content for message in request.messages)
            return AIResponse(content="stubbed", model="qwen3:14b", finish_reason="stop")

        mock_generate.side_effect = capture

        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            inside_response = client.post("/chat", json={"text": "how many synthetic samples?", "session_id": "s"})
            outside_response = client.post("/chat", json={"text": "when was the retrofit authorised?", "session_id": "s"})

    assert inside_response.status_code == 200
    assert outside_response.status_code == 200
    assert mock_generate.await_count == 2, "both messages should have reached the model"

    prompt = "\n".join(captured)
    assert INSIDE in prompt, "the configured root's passage never reached the model"
    assert OUTSIDE not in prompt, "a document outside every configured root reached the model"


def test_post_chat_does_not_launch_an_application_for_a_question_about_a_wake_word(tmp_path, corpus):
    """F2 through the real route: the sentence names Microsoft Word and must not be treated as a command.

    `ApplicationLauncher.launch` is patched rather than allowed to run - Word is not installed on a build
    agent, and more to the point the failure being pinned is the *decision to try*, not whether the
    launch then goes on to succeed. Before the fix this call was awaited once with `query='Word'`.

    What this does not assert, and why: the reply for this sentence is not the model's. A separate,
    pre-existing classifier (`DeterministicAnalyzer.analyze`, `mj/reasoning/analyzer.py`) reads any
    APPLICATION entity as a request to control a program, so the turn is classified SYSTEM_ACTION and
    ends in the cascade's canned "I'm not sure what specific action to take here". That is an
    intent-classification defect outside F2's boundary, so this test pins only what F2 changed: no
    application was launched. Measured before and after on both trees.
    """
    inside, _outside = corpus
    (inside / "lab-notes.md").write_text(
        f"# Lab notes\n\n{INSIDE}\n\n## Synthetic sample budget\n\nOnly this section knows the number.\n",
        encoding="utf-8",
    )
    app, database_url = _chat_app(tmp_path, inside)
    asyncio.run(_index_into_chat_db(database_url, inside))

    with (
        patch("mj.tools.system.applications.launcher.ApplicationLauncher.launch", new_callable=AsyncMock) as launch,
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", new_callable=AsyncMock
        ) as mock_generate,
    ):
        mock_generate.return_value = AIResponse(content="stubbed", model="qwen3:14b", finish_reason="stop")
        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            response = client.post(
                "/chat",
                json={
                    "text": "According to the wake word section, how many synthetic samples were used?",
                    "session_id": "wake",
                },
            )

    assert response.status_code == 200
    assert launch.await_count == 0, f"'wake word' was routed to application control: {launch.await_args_list}"


def test_post_chat_does_route_an_explicit_open_command_to_application_control(tmp_path, corpus):
    """The other half of the same pair, so the test above cannot pass by refusing everything."""
    inside, _outside = corpus
    app, _database_url = _chat_app(tmp_path, inside)

    with (
        patch(
            "mj.tools.system.applications.launcher.ApplicationLauncher.launch", new_callable=AsyncMock
        ) as launch,
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.generate", new_callable=AsyncMock
        ) as mock_generate,
    ):
        mock_generate.return_value = AIResponse(content="stubbed", model="qwen3:14b", finish_reason="stop")
        with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
            response = client.post("/chat", json={"text": "Open Microsoft Word", "session_id": "open"})

    assert response.status_code == 200
    assert launch.await_count >= 1, "'Open Microsoft Word' no longer reaches application control"
    queries = [str(call.kwargs.get("query", "")) for call in launch.await_args_list]
    assert queries, "the launcher was called without a query"
    assert all("word" in query.lower() for query in queries), f"a different application was launched: {queries}"


# ==========================================
# 4. The write side and the read side agree
# ==========================================


@pytest.mark.asyncio
async def test_a_file_indexed_from_outside_a_root_is_stored_but_never_retrieved(manager, tmp_path):
    """Indexing and retrieval must be scoped by the same thing, in opposite directions.

    `index <file>` is the documented way to index one file from outside a folder, and it records the
    file's own parent as its root - so the index legitimately holds more than the boundary shows. The
    invariant that matters is that the boundary is the *reading* of it: the row exists, is visible to
    the CLI, and can never be shown at chat time.
    """
    from mj.persistence.repositories.document_repository import DocumentRepository

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "stray.md").write_text(f"# stray\n\n{INSIDE}\n", encoding="utf-8")
    await index(manager, elsewhere)

    root = tmp_path / "configured"
    root.mkdir()

    async with manager.session() as db:
        stored = await DocumentRepository(db).all_chunks()
        outcome, items = await run_turn_documents(
            text="synthetic samples?", db=db, settings=settings_for(str(root))
        )

    assert len(stored) == 1, "the file should be in the index - the CLI can still find it"
    assert outcome.status == "DOCUMENTS_NONE"
    assert items == []
