"""Hindi, Hinglish and English retrieval, against the real local embedding model.

The reason this file is separate from `test_document_retrieval.py` is the model. Everything else stubs
the embedding model with a tiny hand-built vector space, because a unit test that ranks passages by
hand-made vectors proves nothing about ranking. This file uses the real one - the same
`paraphrase-multilingual-MiniLM-L12-v2` the memory system already loads - so what it asserts is the
property the product actually depends on: a question asked in one language finds a passage written in
another.

**It is opt-in, and skipped by default.** The model is ~225MB; a test suite that silently downloads it
is a bad neighbour, and the engine resolves its model cache relative to the working directory, so CI
would fetch it from the network. Set `MJ_TEST_REAL_EMBEDDINGS=1` to run these:

    MJ_TEST_REAL_EMBEDDINGS=1 uv run --package mj-engine pytest apps/mj-engine/mj/tests/unit/test_document_multilingual.py -q

The numbers this file asserts were measured on this machine against the real model and are recorded in
`mj.documents.retrieval`'s module docstring; they are not guesses. If a future model change moves them,
this is where it shows up.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio

from mj.documents.ingest import DocumentIndexService
from mj.documents.retrieval import DocumentRetriever
from mj.persistence.database import DatabaseManager

pytestmark = pytest.mark.skipif(
    os.environ.get("MJ_TEST_REAL_EMBEDDINGS") != "1",
    reason="needs the real ~225MB local embedding model; set MJ_TEST_REAL_EMBEDDINGS=1 to run",
)

EXTENSIONS = frozenset({".md", ".txt"})

CORPUS = {
    "network.md": (
        "# Home network\n\n"
        "The home Wi-Fi is called MJ-Home and the password is printed on the sticker "
        "underneath the router.\n"
        "घर का वाई-फाई नेटवर्क का नाम MJ-Home है और पासवर्ड राउटर के नीचे लगे स्टिकर पर लिखा है।\n"
    ),
    "finance.md": (
        "# Quarterly numbers\n\n"
        "Revenue for the East region was 2270 thousand euro with a gross margin of 41 percent. "
        "The West region has the worst margin at 13.1 percent.\n"
        "पूर्व क्षेत्र की आय 2270 हज़ार यूरो रही और सकल मार्जिन 41 प्रतिशत था। "
        "पश्चिम क्षेत्र का मार्जिन सबसे कम 13.1 प्रतिशत है।\n"
    ),
}

# (query, file it must find, why this pair is a real test)
CASES = [
    ("what is the wifi password", "network.md", "English query, English passage"),
    ("वाई-फाई का पासवर्ड क्या है", "network.md", "Devanagari query, bilingual passage"),
    ("wifi ka password kya hai", "network.md", "Hinglish query - Latin script, Hindi grammar"),
    ("which region has the worst margin", "finance.md", "English query, English passage"),
    ("पश्चिम क्षेत्र का मार्जिन कितना है", "finance.md", "Devanagari query naming the right region"),
    ("east region ki revenue kitni thi", "finance.md", "Hinglish query, English passage"),
    ("which region had the highest revenue", "finance.md", "a different fact from the same passage"),
]

# Questions nothing in this corpus answers. If any of these retrieves a passage, the floor has a false
# positive and that is a security-relevant failure, not a cosmetic one: it puts unrelated untrusted text
# in front of the model.
IRRELEVANT = [
    "who won the 1983 cricket world cup",
    "what is the capital of Peru",
    "how do I disable windows telemetry",
    "my tooth hurts and I need a dentist",
    "recipe for garlic pasta",
    # Hinglish, and the floor has to refuse it in this language exactly as in English. There is no
    # quarter named anywhere in this corpus, so this is an unanswerable question rather than a hard one -
    # which is the more useful test anyway: it asks whether the floor holds across scripts rather than
    # whether the model is clever.
    "pachaara hisa kaun sa hai",
    "कौन सा महीना चल रहा है",
]


@pytest_asyncio.fixture
async def manager():
    instance = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await instance.init_db()
    yield instance
    await instance.close()


@pytest_asyncio.fixture
async def corpus(manager, tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    for name, body in CORPUS.items():
        (root / name).write_bytes(body.encode("utf-8"))
    async with manager.session() as db:
        await DocumentIndexService(db).index_paths([root], extensions=EXTENSIONS)
    return root


async def retrieve(manager, query: str, **kwargs):
    async with manager.session() as db:
        return await DocumentRetriever(db, root_paths=None).retrieve(query, **kwargs)


@pytest.mark.asyncio
async def test_the_real_model_loads_offline(manager):
    """If this fails, every other test here is vacuous - a stub would silently make them pass."""
    async with manager.session() as db:
        assert await DocumentRetriever(db, root_paths=None).retrieve("anything") == []  # empty index, not an error

    from mj.memory.embeddings import get_embedding_service

    vector = await __import__("asyncio").to_thread(get_embedding_service().embed, "hello")
    assert vector is not None
    assert len(vector) == 384


@pytest.mark.asyncio
@pytest.mark.parametrize(("query", "expected_file", "why"), CASES, ids=[case[0] for case in CASES])
async def test_a_question_in_one_script_finds_a_passage_in_another(manager, corpus, query, expected_file, why):
    found = await retrieve(manager, query, top_k=3)

    assert found, f"{why}: nothing retrieved for {query!r}"
    assert found[0].filename == expected_file, (
        f"{why}: {query!r} retrieved {found[0].filename!r} instead of {expected_file!r} "
        f"(scores: {[(p.filename, p.score) for p in found]})"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("query", IRRELEVANT, ids=[q[:20] for q in IRRELEVANT])
async def test_an_unrelated_question_returns_nothing(manager, corpus, query):
    """The floor, against the real model and real scores - not a stub that makes this trivial."""
    assert await retrieve(manager, query, top_k=3, min_similarity=0.30) == []


@pytest.mark.asyncio
async def test_the_passages_themselves_are_indexed_and_cited(manager, corpus):
    found = await retrieve(manager, "वाई-फाई का पासवर्ड क्या है", top_k=1)

    assert found
    passage = found[0]
    assert passage.filename == "network.md"
    assert passage.file_type == ".md"
    assert passage.document_id and passage.chunk_id
    assert passage.line_start >= 1 and passage.line_end >= passage.line_start
    # The stored passage is the file's own text, Devanagari and all.
    assert "घर का वाई-फाई" in passage.content
    assert "MJ-Home" in passage.content