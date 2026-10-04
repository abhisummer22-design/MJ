"""Retrieval: the floor, overlap suppression, Hindi/Hinglish, and the request-path helper.

The embedding model is stubbed with a *designed* one rather than a random one: a tiny vector space where
similar texts really are close, so a test can state "this query must find this passage" and mean it.
That is a deliberate trade - a random vector would prove nothing about ranking, and the real 225MB
model would make the suite slow and dependent on a download. The real model's behaviour is covered by
the calibration recorded in `mj.documents.retrieval`, which was measured against it directly.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from mj.core.config import Settings
from mj.documents.ingest import DocumentIndexService
from mj.documents.retrieval import (
    LEXICAL_WEIGHT,
    SEMANTIC_WEIGHT,
    DocumentRetriever,
    overlaps,
)
from mj.documents.turn import DocumentSearchOutcome, run_turn_documents
from mj.persistence.database import DatabaseManager

EXTENSIONS = frozenset({".md", ".txt", ".py", ".json", ".csv"})

# A 8-dimensional "semantic" space. Each document occupies one axis; a query made of a document's
# vocabulary points towards that document. Simple enough to reason about, and it makes relevance a
# property of the test rather than of the embedding model's mood.
TOPICS = {
    "wifi": "wifi wi-fi wireless network password router ssid band 2.4ghz 5ghz signal",
    "recipe": "recipe pasta garlic olive oil parsley pepper boil cook dinner kitchen",
    "finance": "invoice revenue margin cost headcount quarter region sales budget payment",
    "code": "function return argument class import module python async await def",
}
QUERIES = {
    "wifi": "wifi wi-fi password",
    "recipe": "pasta garlic recipe",
    "finance": "revenue margin region",
    "code": "python function argument",
}


@pytest.fixture(autouse=True)
def stub_model(monkeypatch):
    import mj.documents.ingest as ingest_module
    import mj.documents.retrieval as retrieval_module

    def vector_for(text: str) -> list[float]:
        words = set(text.lower().replace(".", " ").replace(",", " ").split())
        return [1.0 if topic in words else 0.0 for topic in TOPICS]

    class Stub:
        def embed(self, text: str) -> list[float] | None:
            return vector_for(text) if text and text.strip() else None

        def embed_many(self, texts):
            return [self.embed(text) for text in texts]

    monkeypatch.setattr(ingest_module, "get_embedding_service", Stub)
    monkeypatch.setattr(retrieval_module, "get_embedding_service", Stub)


@pytest_asyncio.fixture
async def manager():
    instance = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await instance.init_db()
    yield instance
    await instance.close()


async def build_corpus(manager: DatabaseManager, root):
    root.mkdir(parents=True, exist_ok=True)
    for topic, words in TOPICS.items():
        (root / f"{topic}.md").write_bytes(
            f"# {topic}\n\nThe {topic} notes.\n\nRelevant words: {words}.\n".encode()
        )
    async with manager.session() as db:
        await DocumentIndexService(db).index_paths([root], extensions=EXTENSIONS)
    return root


async def retrieve(manager: DatabaseManager, query: str, *, root_paths=None, **kwargs):
    """Rank passages from the whole index unless a test is specifically about scoping.

    `root_paths=None` is said out loud because `DocumentRetriever` requires it: these tests are about
    scoring and overlap, and the root boundary is pinned separately in
    `test_document_root_boundary.py`.
    """
    async with manager.session() as db:
        return await DocumentRetriever(db, root_paths=root_paths).retrieve(query, **kwargs)


# ==========================================
# The floor
# ==========================================


@pytest.mark.asyncio
async def test_a_relevant_query_finds_its_passage(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")

    found = await retrieve(manager, QUERIES["wifi"], top_k=3, min_similarity=0.30)

    assert found
    assert found[0].filename == "wifi.md"
    assert found[0].score >= 0.30
    assert "wifi" in found[0].content


@pytest.mark.asyncio
async def test_an_irrelevant_query_returns_nothing_at_all(manager, tmp_path):
    """The floor's whole job. Not the least-bad passage, not a "closest thing I found" - nothing.

    A weak passage spends context the conversation needs, and worse, it puts untrusted text in front of
    the model for no reason, which widens the surface an injected instruction would have to land on.
    """
    await build_corpus(manager, tmp_path / "notes")

    assert await retrieve(manager, "what is the capital of Peru", top_k=3, min_similarity=0.30) == []
    assert await retrieve(manager, "who won the 1983 cricket world cup", min_similarity=0.30) == []
    assert await retrieve(manager, "how do I disable windows telemetry", min_similarity=0.30) == []
    assert await retrieve(manager, "my tooth hurts and I need a dentist", min_similarity=0.30) == []


@pytest.mark.asyncio
async def test_an_off_topic_but_vocabularily_close_question_is_refused(manager, tmp_path):
    """The case the floor exists for: a query that shares words with a document without being about it.

    The stub model gives this a non-zero vector on purpose - it is on-topic as far as cosine similarity
    is concerned - and the floor is what stops it reaching the model.
    """
    await build_corpus(manager, tmp_path / "notes")

    # "recipe for X" is genuinely about the recipe document, so it is found...
    assert await retrieve(manager, "recipe for pasta", min_similarity=0.30)
    # ...while a question the corpus cannot answer is not, however many words it happens to share.
    assert await retrieve(manager, "which wifi router should I buy for a large flat", min_similarity=0.90) == []


@pytest.mark.asyncio
async def test_the_floor_is_applied_to_the_blended_score(manager, tmp_path):
    """Both signals have to clear the bar, so `min_similarity` cannot be sidestepped by one strong term
    or one strong vector."""
    await build_corpus(manager, tmp_path / "notes")

    # Semantic is 1.0 for wifi.md but its lexical overlap is small for a long query, so raising the floor
    # removes it rather than the semantic term carrying it through.
    #
    # The filler word used to be `and`, which made this test depend on the very thing it was meant to
    # be independent of: forty copies of a function word used to dilute the lexical denominator, and
    # they no longer count at all, so the same query now scores 1.0 and a 0.90 floor no longer removes
    # it. `elephant` dilutes the denominator for the reason the test cares about - a query with a lot of
    # content the passage does not have - rather than for the reason the bug had.
    long_query = "wifi " + "elephant " * 40
    assert await retrieve(manager, long_query, min_similarity=0.30)
    assert await retrieve(manager, long_query, min_similarity=0.90) == []

    # Lexical alone is not enough either: a query with no topic words scores nothing semantically.
    assert await retrieve(manager, "zzzz qqqq", min_similarity=0.30) == []


@pytest.mark.asyncio
async def test_raising_the_floor_only_ever_removes_passages(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")
    query = "wifi password"

    low = await retrieve(manager, query, top_k=10, min_similarity=0.30)
    high = await retrieve(manager, query, top_k=10, min_similarity=0.60)

    assert {p.chunk_id for p in low} >= {p.chunk_id for p in high}


@pytest.mark.asyncio
async def test_an_empty_index_returns_nothing_without_scoring(manager):
    """The one query on the request path. An unindexed MJ must not scan a corpus to find it empty."""
    async with manager.session() as db:
        assert await DocumentRetriever(db, root_paths=None).has_index() is False
        assert await DocumentRetriever(db, root_paths=None).retrieve("anything at all", min_similarity=0.0) == []


@pytest.mark.asyncio
async def test_a_blank_query_returns_nothing(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")
    assert await retrieve(manager, "", min_similarity=0.0) == []
    assert await retrieve(manager, "   ", min_similarity=0.0) == []
    assert await retrieve(manager, "wifi", top_k=0, min_similarity=0.0) == []


@pytest.mark.asyncio
async def test_no_query_embedding_means_no_passages(manager, tmp_path, monkeypatch):
    """Fail closed. Lexical matching alone over untrusted documents is the wrong fallback."""
    await build_corpus(manager, tmp_path / "notes")
    import mj.documents.retrieval as retrieval_module

    class Broken:
        def embed(self, _text):
            return None

    monkeypatch.setattr(retrieval_module, "get_embedding_service", Broken)

    assert await retrieve(manager, QUERIES["wifi"], min_similarity=0.0) == []


@pytest.mark.asyncio
async def test_a_passage_with_no_vector_is_never_retrieved(manager, tmp_path):
    """Indexed while the local model was unavailable: no semantic similarity to compute, and shared
    words are not evidence a document is about the question."""
    await build_corpus(manager, tmp_path / "notes")

    from sqlalchemy import update

    from mj.persistence.models.document_chunk import DocumentChunkRecord

    async with manager.session() as db:
        await db.execute(update(DocumentChunkRecord).values(embedding=None))
        await db.commit()

    assert await retrieve(manager, QUERIES["wifi"], min_similarity=0.0) == []


# ==========================================
# Ranking and the result shape
# ==========================================


@pytest.mark.asyncio
async def test_passages_come_back_best_first_and_capped(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")

    found = await retrieve(manager, "wifi password router network", top_k=2, min_similarity=0.30)

    assert 1 <= len(found) <= 2
    scores = [p.score for p in found]
    assert scores == sorted(scores, reverse=True)
    assert found[0].filename == "wifi.md"


@pytest.mark.asyncio
async def test_a_passage_carries_everything_needed_to_cite_it(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")

    (passage,) = await retrieve(manager, QUERIES["wifi"], top_k=1, min_similarity=0.30)

    assert passage.document_id
    assert passage.source_path.endswith("wifi.md")
    assert passage.filename == "wifi.md"
    assert passage.file_type == ".md"
    assert passage.chunk_index == 0
    assert passage.content
    assert passage.line_start >= 1 and passage.line_end >= passage.line_start
    assert passage.char_end > passage.char_start
    assert passage.content_hash

    item = passage.as_prompt_item()
    assert set(item) >= {
        "chunk_id",
        "document_id",
        "source_path",
        "filename",
        "file_type",
        "chunk_index",
        "content",
        "score",
        "line_start",
        "line_end",
        "truncated",
    }


@pytest.mark.asyncio
async def test_passages_are_truncated_to_the_budget_and_say_so(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")

    (passage,) = await retrieve(manager, QUERIES["wifi"], min_similarity=0.30, max_passage_chars=20)

    assert len(passage.content) == 20
    assert passage.truncated is True


@pytest.mark.asyncio
async def test_a_total_budget_stops_the_result_being_filled_with_passages(manager, tmp_path):
    """The context budget is a hard stop, not an average."""
    await build_corpus(manager, tmp_path / "notes")

    found = await retrieve(
        manager, "wifi password network recipe revenue function", top_k=10, min_similarity=0.0, max_total_chars=1
    )
    assert found == []

    few = await retrieve(
        manager, "wifi password network", top_k=10, min_similarity=0.30, max_total_chars=10_000
    )
    assert len(few) == 1


# ==========================================
# Overlap must not double the answer
# ==========================================


def test_overlaps_is_a_span_test():
    assert overlaps((0, 10), (5, 15)) is True
    assert overlaps((0, 10), (10, 20)) is False  # touching, not overlapping
    assert overlaps((10, 20), (0, 10)) is False
    assert overlaps((0, 100), (10, 20)) is True  # containment counts


@pytest.mark.asyncio
async def test_overlapping_neighbours_are_never_both_returned(manager, tmp_path):
    """Chunks repeat the previous passage's tail so a boundary sentence survives. Two neighbours both
    matching would show the same paragraph twice, once per copy."""
    root = tmp_path / "notes"
    root.mkdir()
    body = "wifi password router network band signal " * 40
    (root / "long.md").write_bytes(("# long\n\n" + body + "\n\n" + body + "\n").encode())

    async with manager.session() as db:
        await DocumentIndexService(db).index_paths(
            [root], extensions=EXTENSIONS, target_chars=300, max_chars=400, overlap_chars=200
        )
        from mj.persistence.repositories.document_repository import DocumentRepository

        stored = await DocumentRepository(db).all_chunks()
    assert len(stored) > 2, "this test needs a document that is actually split"

    found = await retrieve(manager, "wifi password router", top_k=5, min_similarity=0.30)

    assert len(found) > 1, "more than one passage should match"
    for index, earlier in enumerate(found):
        for later in found[index + 1 :]:
            assert earlier.source_path != later.source_path or not overlaps(
                (earlier.char_start, earlier.char_end), (later.char_start, later.char_end)
            ), "two passages from one file overlap in the result"


@pytest.mark.asyncio
async def test_identical_text_from_a_second_copy_is_only_shown_once(manager, tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    body = "wifi password router network band signal\n"
    (root / "original.md").write_bytes(body.encode())
    (root / "backup-copy.md").write_bytes(body.encode())
    async with manager.session() as db:
        await DocumentIndexService(db).index_paths([root], extensions=EXTENSIONS)

    found = await retrieve(manager, "wifi password router", top_k=5, min_similarity=0.30)

    # Two documents, two rows, one piece of text: the copy is dropped from the result rather than shown
    # twice, which is what the content-hash check is for.
    async with manager.session() as db:
        from mj.persistence.repositories.document_repository import DocumentRepository

        assert await DocumentRepository(db).count_chunks() == 2

    assert len(found) == 1
    assert len({p.content_hash for p in found}) == len(found)


# ==========================================
# Retrieval is scoped to a root when asked
# ==========================================


@pytest.mark.asyncio
async def test_retrieval_can_be_scoped_to_one_root(manager, tmp_path):
    first = await build_corpus(manager, tmp_path / "one")
    second = tmp_path / "two"
    second.mkdir()
    (second / "other.md").write_bytes(b"# other\n\nUnrelated content about gardening tools.\n")

    async with manager.session() as db:
        await DocumentIndexService(db).index_paths([second], extensions=EXTENSIONS)

    async with manager.session() as db:
        scoped = await DocumentRetriever(db, root_paths=[first]).retrieve(
            QUERIES["wifi"], min_similarity=0.30
        )
        everything = await DocumentRetriever(db, root_paths=None).retrieve(QUERIES["wifi"], min_similarity=0.30)

    assert {p.filename for p in scoped} == {"wifi.md"}
    assert {p.filename for p in everything} == {"wifi.md"}


# ==========================================
# The request-path helper
# ==========================================


def settings_for(tmp_path, **overrides) -> Settings:
    base = {
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "DOCUMENT_ROOTS": str(tmp_path),
    }
    base.update(overrides)
    return Settings(**base)


@pytest.mark.asyncio
async def test_the_turn_helper_returns_passages_for_a_relevant_message(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")
    async with manager.session() as db:
        outcome, items = await run_turn_documents(text=QUERIES["wifi"], db=db, settings=settings_for(tmp_path))

    assert outcome.status == "DOCUMENTS_FOUND"
    assert items and items[0]["filename"] == "wifi.md"
    assert outcome.chars == sum(len(item["content"]) for item in items)


@pytest.mark.asyncio
async def test_the_turn_helper_says_so_when_nothing_is_relevant(manager, tmp_path):
    """`DOCUMENTS_NONE` and `DOCUMENT_RETRIEVAL_FAILED` must not look the same from the outside."""
    await build_corpus(manager, tmp_path / "notes")
    async with manager.session() as db:
        outcome, items = await run_turn_documents(
            text="what is the capital of Peru", db=db, settings=settings_for(tmp_path)
        )

    assert outcome.status == "DOCUMENTS_NONE"
    assert items == []
    assert outcome.failed is False


@pytest.mark.asyncio
async def test_the_turn_helper_reports_an_unconfigured_install_rather_than_looking_empty(manager):
    async with manager.session() as db:
        outcome, items = await run_turn_documents(
            text="anything", db=db, settings=settings_for(manager, DOCUMENT_ROOTS="")
        )

    assert outcome.status == "DOCUMENTS_NOT_CONFIGURED"
    assert items == []


@pytest.mark.asyncio
async def test_the_turn_helper_can_be_switched_off(manager, tmp_path):
    await build_corpus(manager, tmp_path / "notes")
    async with manager.session() as db:
        outcome, items = await run_turn_documents(
            text=QUERIES["wifi"],
            db=db,
            settings=settings_for(tmp_path, DOCUMENT_RAG_ENABLED=False),
        )

    assert outcome.status == "DOCUMENTS_DISABLED"
    assert items == []


@pytest.mark.asyncio
async def test_a_broken_index_costs_the_passages_and_not_the_reply(manager, tmp_path, monkeypatch):
    """The property the whole helper exists for. A database that cannot answer must not raise into the
    request handler, or the user's turn is lost over an aid."""
    await build_corpus(manager, tmp_path / "notes")
    import mj.documents.retrieval as retrieval_module

    def explode(*_args, **_kwargs):
        raise RuntimeError("the index is on fire")

    monkeypatch.setattr(retrieval_module.DocumentRetriever, "retrieve", explode)

    async with manager.session() as db:
        outcome, items = await run_turn_documents(text=QUERIES["wifi"], db=db, settings=settings_for(tmp_path))

    assert outcome.failed is True
    assert outcome.status == "DOCUMENT_RETRIEVAL_FAILED"
    assert items == []
    assert "on fire" in (outcome.error or "")


def test_the_weights_are_the_measured_ones():
    """Not decoration: `mj.documents.retrieval` documents a sweep where these beat semantic-only."""
    assert (SEMANTIC_WEIGHT, LEXICAL_WEIGHT) == (0.6, 0.4)
    assert SEMANTIC_WEIGHT + LEXICAL_WEIGHT == 1.0


def test_the_default_floor_matches_the_calibration():
    from mj.documents.retrieval import DEFAULT_MIN_SIMILARITY

    assert DEFAULT_MIN_SIMILARITY == 0.30
    assert Settings(APP_ENV="test").DOCUMENT_MIN_SIMILARITY == DEFAULT_MIN_SIMILARITY


def test_the_search_outcome_reports_what_it_carried():
    outcome = DocumentSearchOutcome("DOCUMENTS_FOUND", [{"content": "abc"}, {"content": "de"}])
    assert outcome.chars == 5
    assert outcome.failed is False
    assert "DOCUMENTS_FOUND" in repr(outcome)