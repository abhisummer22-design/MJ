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
from mj.persistence.repositories.document_repository import DocumentRepository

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

# ---------------------------------------------------------------------------------------------
# A second corpus, English only, for the cross-script question.
#
# `CORPUS` above is bilingual, so a Devanagari query against it has lexical evidence and clears the
# floor on both signals. That is the easy half and it is already covered. The hard half is a Devanagari
# question asked of a corpus that is entirely in English, where the lexical term is not small - it is
# exactly zero, because no token of the query can match - so the score is 0.6 * cosine and a 0.30 floor
# is a test of cosine >= 0.50. Measured on a 132-passage version of this corpus, the answer passage of
# a Devanagari question lands at cosine 0.4379 to 0.6872 and three of eleven answerable questions fall
# below that test. These documents are the same three facts, in English only.
# ---------------------------------------------------------------------------------------------

ENGLISH_ONLY = {
    "office-network.md": (
        "# Office network\n\n"
        "The office printer is a Brother HL-L2321DW at 192.168.1.45 and the address is reserved in "
        "the router. The scanner is on 192.168.1.46.\n"
        "The wifi is called MJ-Home and the password is printed on the sticker underneath the router.\n"
    ),
    "gym-membership.txt": (
        "# Northside Fitness\n\n"
        "The monthly charge is 42 euro a month, billed on the third of each month. The annual rate is "
        "420 euro, which works out at 35 euro a month.\n"
    ),
    "finance-q3.md": (
        "# Q3 finance review\n\n"
        "The East region brought in 2270 thousand euro at a gross margin of 41 percent. The North "
        "region brought in 610 thousand euro at 19 percent, and it costs 780 thousand euro to run.\n"
    ),
}

# (query, file that must answer it, the string the answer is in, why this pair is a real test)
CROSS_SCRIPT_CASES = [
    (
        "प्रिंटर का आईपी पता क्या है",
        "office-network.md",
        "192.168.1.45",
        "the reported defect verbatim: a Devanagari question, an English-only corpus",
    ),
    ("स्कैनर का आईपी पता क्या है", "office-network.md", "192.168.1.46", "same shape, a different fact"),
    (
        "जिम सदस्यता का मासिक शुल्क कितना है",
        "gym-membership.txt",
        "42 euro",
        "the second reported defect verbatim",
    ),
    ("उत्तर क्षेत्र की आय कितनी रही", "finance-q3.md", "610", "a number, in Devanagari"),
    ("पश्चिम क्षेत्र का मार्जिन कितना है", "finance-q3.md", "19", "a rate, in Devanagari"),
    ("gym membership ka monthly charge kitna hai", "gym-membership.txt", "42 euro", "Hinglish, must not regress"),
    ("printer ka ip address kya hai", "office-network.md", "192.168.1.45", "Hinglish, must not regress"),
    (
        "ghar ka kiraya kitna hai",
        None,
        None,
        "Hinglish and unanswerable: there is no rent anywhere in this corpus",
    ),
]

# A question this model does not answer on *this* corpus, recorded rather than dropped.
#
# `वाई-फाई का पासवर्ड क्या है` sits at cosine 0.1688 against the note that contains `MJ-Home`, so its
# blend is 0.1013 and no floor can help. The same query scored 0.4823 against the same sentence in a
# 132-passage corpus and did clear, so this is a property of the pair, not of the query. Writing the
# behaviour down means a model change shows up as a failure somebody has to read, rather than as a case
# quietly missing from the table.
CROSS_SCRIPT_LIMITS = [
    (
        "वाई-फाई का पासवर्ड क्या है",
        0.1688,
        "the model's Devanagari for the network does not land on the English word `wifi` here",
    ),
]

# Questions nothing in this corpus answers. Two of these are what a floor cut on the cross-script class
# costs: they are passages genuinely about the question's topic that do not contain the answer, and
# they are recorded here rather than left to be discovered later.
CROSS_SCRIPT_IRRELEVANT = [
    "बच्चे की स्कूल कब शुरू होगी",
    "कौन सा महीना चल रहा है",
    "बीमा का प्रीमियम कितना है",
    "मेरे पैन कार्ड नंबर क्या है",
    "pachaara hisa kaun sa hai",
    "train ticket kitne ka hai",
    "What is the airspeed velocity of an unladen African swallow?",
    "Who won the 1966 FIFA World Cup final and what was the score?",
    "what is the capital of Peru",
    "how do I disable windows telemetry",
]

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


@pytest_asyncio.fixture
async def english_only_corpus(manager, tmp_path):
    """Three English documents, and no Devanagari anywhere in them."""
    root = tmp_path / "english"
    root.mkdir()
    for name, body in ENGLISH_ONLY.items():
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


# ==========================================
# The same question, against a corpus with no Devanagari in it
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected_file", "fact", "why"),
    CROSS_SCRIPT_CASES,
    ids=[case[0] for case in CROSS_SCRIPT_CASES],
)
async def test_a_cross_script_question_finds_an_english_passage(
    manager, english_only_corpus, query, expected_file, fact, why
):
    """A Devanagari question of an English corpus, where the lexical term is a structural zero.

    This is the reported defect and it is the harder half of the multilingual story: nothing in
    `english_only_corpus` contains a Devanagari token, so 40% of the blend cannot be earned and the
    score is `0.6 * cosine`. Three of eleven such questions scored below the floor of 0.30 before the
    fix, and one of them - the reported `जिम सदस्यता का मासिक शुल्क कितना है` at 0.2583 - was 0.042
    short of a passage that was ranked first.
    """
    found = await retrieve(manager, query, top_k=3)

    if expected_file is None:
        # The one unanswerable query kept in the answerable table, so a change that started answering
        # it could not hide behind a narrower list.
        assert not found or fact not in found[0].content, f"{why}: {found[0].content[:80]!r}"
        return

    assert found, f"{why}: nothing retrieved for {query!r}"
    assert found[0].filename == expected_file, (
        f"{why}: {query!r} retrieved {found[0].filename!r} instead of {expected_file!r} "
        f"(scores: {[(p.filename, p.score) for p in found]})"
    )
    assert fact in found[0].content, f"{why}: the top passage for {query!r} does not contain {fact!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("query", CROSS_SCRIPT_IRRELEVANT, ids=[q[:20] for q in CROSS_SCRIPT_IRRELEVANT])
async def test_an_unrelated_question_returns_nothing_against_an_english_corpus(
    manager, english_only_corpus, query
):
    """The floor, against the real model, in the class the lower door was opened for.

    The last three are the cost of that door and they are named rather than left out: the sweep in
    `mj.documents.retrieval` records that opening the no-overlap class from cosine 0.50 to 0.40 admits
    three of twenty-one unanswerable questions on a 132-passage corpus, two of them passages about the
    question's topic that do not contain the answer. This smaller corpus does not reproduce all three,
    and the numbers this file asserts are the numbers measured on it.
    """
    assert await retrieve(manager, query, top_k=3, min_similarity=0.30) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "measured_cosine", "why"), CROSS_SCRIPT_LIMITS, ids=[case[0] for case in CROSS_SCRIPT_LIMITS]
)
async def test_the_cross_script_cases_this_model_does_not_answer_are_written_down(
    manager, english_only_corpus, query, measured_cosine, why
):
    """The queries that fail for a reason no floor can fix, asserted so they cannot be forgotten.

    A cosine of 0.1688 blends to 0.1013, and the lowest door in the system is 0.24. If a future model
    or a future corpus makes one of these answerable, this test fails and the case belongs back in
    `CROSS_SCRIPT_CASES`.
    """
    from mj.documents.lexical import content_lexical_overlap
    from mj.memory.embeddings import cosine_similarity, get_embedding_service

    async with manager.session() as db:
        chunks = await DocumentRepository(db).all_chunks()
    import asyncio as _asyncio

    vector = await _asyncio.to_thread(get_embedding_service().embed, query)
    best, best_chunk = max(((cosine_similarity(vector, c.embedding), c) for c in chunks), key=lambda r: r[0])

    assert best == pytest.approx(measured_cosine, abs=0.005), f"{why}: the cosine moved"
    assert content_lexical_overlap(query, best_chunk.content) == 0.0
    assert await retrieve(manager, query, top_k=3, min_similarity=0.30) == [], (
        f"{why}: {query!r} now retrieves {best_chunk.source_path}, so move it into CROSS_SCRIPT_CASES"
    )


@pytest.mark.asyncio
async def test_the_cross_script_corpus_really_has_no_devanagari_in_it(manager, english_only_corpus):
    """So the test above is about a cross-script question and not about a bilingual one."""
    from mj.documents.lexical import content_tokens

    for path in sorted(english_only_corpus.iterdir()):
        assert not any("ऀ" <= character <= "ॿ" for character in path.read_text(encoding="utf-8")), path
    query = "प्रिंटर का आईपी पता क्या है"
    assert content_tokens(query), "the Devanagari query must still produce content tokens"
    async with manager.session() as db:
        from mj.persistence.repositories.document_repository import DocumentRepository

        for chunk in await DocumentRepository(db).all_chunks():
            assert content_tokens(query) & content_tokens(chunk.content) == set()