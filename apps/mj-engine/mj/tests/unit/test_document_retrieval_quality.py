"""Retrieval quality on the real path: function words must not carry a score, and a cross-script
question must not be held to a two-signal floor when only one signal exists.

**Both defects here were measured, not suspected**, against the real local model on a 132-passage
corpus of ordinary English notes; `mj.documents.retrieval` records the numbers. Each test says which
of the two it would have caught. The questions marked *before the fix* return a passage on the
original code and return nothing now.

**What the embedding model is here, and what is not.** It is a *designed* stub: a 25-dimensional
space with a small baseline on every dimension and one axis per topic, so a query about the office
printer really does point at the office printer. 25 dimensions is not decoration. In a 3-dimensional
one-hot space two unrelated texts sit at cosine 0.63 or 1.0, and a defect that needs the semantic term
to be *merely weak* - which is what both of these are - cannot reproduce at all. Here an unrelated
pair sits at 0.375, the same order as the 0.2102 the real model gives the swallow question against
`HANDOVER.md`. What this file does not claim is anything about the real model's multilingual ability:
that is pinned in `test_document_multilingual.py`, which loads the real 225MB model and is opt-in.

Nothing here calls an internal helper with a hand-built object. Every assertion goes through
`DocumentRetriever.retrieve`, and the two-floor rule is tested by writing a vector into the index
rather than by patching the comparison that implements it.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import update

from mj.documents.ingest import DocumentIndexService
from mj.documents.retrieval import DocumentRetriever
from mj.persistence.database import DatabaseManager
from mj.persistence.models.document_chunk import DocumentChunkRecord

EXTENSIONS = frozenset({".md", ".txt"})

DIMENSIONS = 25
BASELINE = 0.12
"""Every dimension carries this, so no two texts are orthogonal.

Not a fudge factor: it is what makes an unrelated pair land at 0.375 rather than at 1.0, which is the
order of magnitude the real model produces for two English sentences about nothing in common. It is
written down here so the reader can see what this stub considers "unrelated" instead of inferring it."""

OFFICE, RELEASE, GYM, OFFTOPIC = 0, 1, 2, 3

KEYWORDS = {
    OFFICE: ("printer", "wifi", "wi-fi", "wireless", "192.168", "scanner", "sticker"),
    RELEASE: ("queue", "rollback", "release", "consumer", "migration"),
    GYM: ("gym", "membership", "fitness", "monthly", "northside"),
    OFFTOPIC: ("airspeed", "swallow", "fifa", "cricket", "cup", "peru", "mortgage", "landlord"),
}
"""Which axis each word claims. `offtopic` is an axis nothing in this corpus uses, so a question about
it is similar to every passage by the baseline alone and by nothing else."""

PINNED_AXIS = {
    "the of and the is a to in it": OFFTOPIC,
    "प्रिंटर का आईपी पता क्या है": OFFICE,
}
"""Two queries are pinned to an axis rather than derived from their words, both for the same reason.

A query with no word of its own sits at the centroid of the space, and the centroid is *more* similar
to a passage than any real query is: 0.58 against the 0.375 an unrelated real query gets here. The
real model does not behave that way - two texts about nothing in particular are not the average text.
So these two are placed on the axis their subject belongs to and the similarity they get is a property
of the space rather than of the query's spelling."""

CORPUS = {
    "office-network.md": (
        "# Office network\n\n"
        "The printer in the corner office is at 192.168.1.45 and the reservation is in the router.\n"
        "The wireless network is called MJ-Home and the password is printed on the sticker underneath.\n"
        "The scanner sits at 192.168.1.46.\n"
    ),
    "gym-membership.txt": (
        "# Northside Fitness\n\n"
        "The monthly charge is 42 euro, taken on the third of each month.\n"
        "There are two branches: the North branch on Vinegar Row, and the Central branch with the pool.\n"
    ),
    "meeting-2024-11-04.md": (
        "# Platform sync\n\n"
        "The queue rewrite is behind and the release date of the twenty-second is at risk.\n"
        "Ria thinks the date can hold if the rollback is written first and tested against production.\n"
        "The old consumer assumes a single node and the new one does not.\n"
    ),
}

# Questions nothing in this corpus answers. Not one of them shares a content word with any passage
# here, which is the whole point: what they share is grammar.
IRRELEVANT = [
    "what is the capital of Peru",
    "What is the airspeed velocity of an unladen African swallow?",
    "who is the landlord of this flat",
    "Who won the 1966 FIFA World Cup final and what was the score?",
    "how much does a mortgage cost in Dublin",
]
"""The first three cleared the 0.30 floor on function words alone before the fix, at 0.4250, 0.3450 and
0.3964. The last two were already refused and are here to keep them that way."""

CROSS_SCRIPT = "प्रिंटर का आईपी पता क्या है"
"""Princhaar ka IP pata kya hai: the reported defect, verbatim. A Devanagari question about a fact that
only exists in an English passage, so no token of it can match anything in the corpus."""


def designed_vector(text: str) -> list[float] | None:
    if not text or not text.strip():
        return None
    vector = [BASELINE] * DIMENSIONS
    axis = PINNED_AXIS.get(text)
    if axis is not None:
        vector[axis] += 1.0
        return vector
    lowered = text.lower()
    for index, words in KEYWORDS.items():
        if any(word in lowered for word in words):
            vector[index] += 1.0
    return vector


def designed_cosine(first: list[float], second: list[float]) -> float:
    dot = sum(x * y for x, y in zip(first, second, strict=True))
    return dot / (math.sqrt(sum(x * x for x in first)) * math.sqrt(sum(x * x for x in second)))


def at_cosine(query: str, cosine: float) -> list[float]:
    """A stored vector that sits at exactly `cosine` from the query's own vector.

    Rotated rather than scaled, because cosine is scale-invariant: a copy of the query's vector at any
    magnitude is still at cosine 1.0. This one leans `cosine` of the way towards the query's direction
    and the rest away from it, which is the only way to *place* a vector at a stated similarity. A
    test that needs one says it here rather than trusting the keyword table to land on it, and the
    number it states is one that was measured.
    """
    query_vector = designed_vector(query)
    norm = math.sqrt(sum(value * value for value in query_vector))
    unit = [value / norm for value in query_vector]
    peak = max(range(DIMENSIONS), key=lambda index: query_vector[index])
    away = [0.0] * DIMENSIONS
    away[(peak + 1) % DIMENSIONS] = 1.0
    along = sum(away[index] * unit[index] for index in range(DIMENSIONS))
    perpendicular = [away[index] - along * unit[index] for index in range(DIMENSIONS)]
    perpendicular_norm = math.sqrt(sum(value * value for value in perpendicular))
    perpendicular = [value / perpendicular_norm for value in perpendicular]
    tail = math.sqrt(max(0.0, 1.0 - cosine * cosine))
    return [cosine * unit[index] + tail * perpendicular[index] for index in range(DIMENSIONS)]


@pytest.fixture(autouse=True)
def stub_model(monkeypatch):
    class Stub:
        def embed(self, text: str) -> list[float] | None:
            return designed_vector(text)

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
    root = tmp_path / "notes"
    root.mkdir()
    for name, body in CORPUS.items():
        (root / name).write_bytes(body.encode("utf-8"))
    return root


async def index(manager: DatabaseManager, *paths) -> None:
    async with manager.session() as db:
        await DocumentIndexService(db).index_paths(list(paths), extensions=EXTENSIONS)


async def retrieve(manager: DatabaseManager, query: str, *, root_paths=None, **kwargs):
    async with manager.session() as db:
        return await DocumentRetriever(db, root_paths=root_paths).retrieve(query, **kwargs)


async def set_embedding(manager: DatabaseManager, filename: str, vector: list[float]) -> None:
    """Give every stored passage of one file a chosen vector.

    A passage's score is `0.6 * cosine + 0.4 * overlap` and both halves matter to what these tests
    assert, so a test that needs a specific cosine writes the vector. It is written through the same
    model, or the row would be dropped for want of a vector instead of for the reason under test.
    """
    async with manager.session() as db:
        await db.execute(
            update(DocumentChunkRecord)
            .where(DocumentChunkRecord.source_path.endswith(filename))
            .values(embedding=vector)
        )
        await db.commit()


def resolved(path: Path) -> str:
    return str(path.resolve())


# ==========================================
# Defect 1: function words are not evidence
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize("query", IRRELEVANT, ids=[q[:26] for q in IRRELEVANT])
async def test_an_unanswerable_question_returns_nothing_at_the_default_floor(manager, corpus, query):
    """The floor's whole job, and the two defects fight over it, so it is stated five ways.

    Nothing here shares a content word with any passage. Before the fix the lexical term counted
    `the`/`is`/`of`/`what` as matches and three of these five cleared 0.30 - the capital of Peru at
    0.4250, the airspeed velocity at 0.3450, the landlord at 0.3964 - which is what put an unrelated
    passage in front of the model.
    """
    await index(manager, corpus)

    assert await retrieve(manager, query) == []


@pytest.mark.asyncio
async def test_the_default_floor_is_what_those_questions_are_compared_against(manager, corpus):
    """So the test above is not passing because a caller passed 0.9.

    `retrieve` defaults `min_similarity` to the module default, and this pins that default to the
    setting, which is the thing a user can change.
    """
    from mj.core.config import Settings
    from mj.documents.retrieval import DEFAULT_MIN_SIMILARITY

    await index(manager, corpus)

    assert DEFAULT_MIN_SIMILARITY == 0.30
    assert Settings(APP_ENV="test").DOCUMENT_MIN_SIMILARITY == DEFAULT_MIN_SIMILARITY


@pytest.mark.asyncio
async def test_a_question_with_no_content_words_at_all_cannot_reach_the_floor(manager, corpus):
    """The extreme of the same defect, and the reason the lexical term needs a stopword list.

    Every token of `the of and the is a to in it` is in the office note. Counted, that is 0.5714 of
    lexical overlap, which is 0.23 of a blended score and clears 0.30 on nothing but grammar.
    """
    await index(manager, corpus)

    assert await retrieve(manager, "the of and the is a to in it") == []


@pytest.mark.asyncio
async def test_the_off_topic_passage_score_drops_when_the_function_words_stop_counting(manager, corpus):
    """The numbers the test above asserts, stated as scores rather than as presence.

    `what is the capital of Peru` scored 0.4250 against every passage in this corpus before the fix -
    0.6*0.375 semantic plus 0.4 of five tokens, three of which were `is`, `the` and `of` and none of
    which was a content word in common - and scores 0.2250 now, which is under both floors. The three
    passages tie, which is why this asserts every score rather than a filename.
    """
    from mj.documents.retrieval import SEMANTIC_ONLY_FLOOR_RATIO

    await index(manager, corpus)
    query = "what is the capital of Peru"
    semantic = designed_cosine(designed_vector(query), designed_vector(CORPUS["meeting-2024-11-04.md"]))

    everything = await retrieve(manager, query, min_similarity=0.0, top_k=10)

    assert len(everything) == len(CORPUS)
    for passage in everything:
        assert passage.score == pytest.approx(0.6 * semantic, abs=0.001)
    # 0.2250 is under the lower door as well as under the main floor
    assert everything[0].score < 0.30 * SEMANTIC_ONLY_FLOOR_RATIO


# ==========================================
# Defect 2: one signal, not two
# ==========================================


@pytest.mark.asyncio
async def test_a_cross_script_question_reaches_the_passage_that_answers_it(manager, corpus):
    """A Devanagari question of an English passage has no lexical evidence available at all.

    The stored vector sits at cosine 0.45 from the query, inside the measured answerable cross-script
    range (0.4379 to 0.6872) and below the 0.50 the two-signal floor demands. The blend is therefore
    0.27: under the 0.30 floor, over the 0.24 that applies when 40% of the score is a structural
    zero. Before the fix: nothing at all. After: the passage, at 0.27.
    """
    await index(manager, corpus)
    placed = at_cosine(CROSS_SCRIPT, 0.45)
    await set_embedding(manager, "office-network.md", placed)

    found = await retrieve(manager, CROSS_SCRIPT)

    assert designed_cosine(designed_vector(CROSS_SCRIPT), placed) == pytest.approx(0.45)
    assert found, "a Devanagari question about the printer retrieved nothing"
    assert found[0].filename == "office-network.md"
    assert found[0].score == pytest.approx(0.27, abs=0.001)


@pytest.mark.asyncio
async def test_the_lower_floor_is_not_opened_to_a_passage_that_shares_a_content_word(manager, corpus):
    """The scoping half, and the reason the exception is not a floor cut.

    The query shares exactly one content word with the meeting note, `rollback`, out of four content
    words, so the lexical term is 0.25 and 40% of the score is available. At cosine 0.30 the blend is
    0.18 + 0.10 = 0.28: above the 0.24 that applies when no content word is shared, below the 0.30
    that applies when one is. A floor cut for everybody would return this; the scoped rule must not.
    """
    await index(manager, corpus)
    query = "who signed off the rollback last quarter"
    placed = at_cosine(query, 0.30)
    await set_embedding(manager, "meeting-2024-11-04.md", placed)

    everything = await retrieve(manager, query, min_similarity=0.0, top_k=10)

    assert everything, "the test needs the passage to be findable at all"
    assert everything[0].filename == "meeting-2024-11-04.md"
    # one shared content word, `rollback`, out of the four content words in the query
    assert everything[0].score == pytest.approx(0.6 * 0.30 + 0.4 * 0.25, abs=0.001)
    assert 0.24 < everything[0].score < 0.30, "the score has to sit between the two floors"
    assert await retrieve(manager, query) == []


@pytest.mark.asyncio
async def test_a_caller_who_asks_for_a_stricter_floor_gets_one_on_both_doors(manager, corpus):
    """The exception is a fraction of the configured floor, not a floor of its own the user cannot move.

    At the 0.30 default the lower door is 0.2400, so a passage at 0.27 comes back. At 0.35 the door is
    0.2800 and it does not; at 0.50 it is 0.40 and it does not. Raising `DOCUMENT_MIN_SIMILARITY` has
    to keep meaning something for a Hindi question.
    """
    await index(manager, corpus)
    await set_embedding(manager, "office-network.md", at_cosine(CROSS_SCRIPT, 0.45))

    assert await retrieve(manager, CROSS_SCRIPT)
    assert await retrieve(manager, CROSS_SCRIPT, min_similarity=0.35) == []
    assert await retrieve(manager, CROSS_SCRIPT, min_similarity=0.50) == []


@pytest.mark.asyncio
async def test_a_devanagari_question_about_a_devanagari_passage_uses_the_lexical_term(manager, tmp_path):
    """The other direction, and the one that must not regress.

    When the passage is in the same script the lexical term is available, so the ordinary floor
    applies and no exception is needed. A Hindi-writing user's corpus is in that position.
    """
    root = tmp_path / "hindi"
    root.mkdir()
    (root / "par-value.md").write_bytes(
        (
            "# पैर वैल्यू\n\n"
            "यह डिवाइस की कीमत बारह सौ रुपये है और वारंटी दो साल की है।\n"
        ).encode("utf-8")
    )
    await index(manager, root)

    found = await retrieve(manager, "इस डिवाइस की कीमत क्या है")

    assert found
    assert found[0].filename == "par-value.md"
    assert found[0].score >= 0.30


# ==========================================
# What must not regress
# ==========================================


@pytest.mark.asyncio
async def test_an_exact_keyword_query_still_finds_its_passage(manager, corpus):
    await index(manager, corpus)

    found = await retrieve(manager, "printer ip address")

    assert found
    assert found[0].filename == "office-network.md"
    assert found[0].score >= 0.30


@pytest.mark.asyncio
async def test_a_literal_value_still_finds_the_passage_that_contains_it(manager, corpus):
    await index(manager, corpus)

    found = await retrieve(manager, "192.168.1.45")

    assert found
    assert "192.168.1.45" in found[0].content


@pytest.mark.asyncio
async def test_a_semantic_paraphrase_still_finds_its_passage(manager, corpus):
    """One content word in common with the passage, and the sentence means the same thing."""

    await index(manager, corpus)

    found = await retrieve(manager, "what address does the office laser device have")

    assert found
    assert found[0].filename == "office-network.md"


@pytest.mark.asyncio
async def test_a_hinglish_query_still_finds_its_passage(manager, corpus):
    await index(manager, corpus)

    found = await retrieve(manager, "gym membership ka monthly charge kitna hai")

    assert found
    assert found[0].filename == "gym-membership.txt"
    assert "42 euro" in found[0].content


@pytest.mark.asyncio
async def test_the_right_document_is_the_only_one_returned_when_several_are_about_it(manager, corpus):
    """Every passage here mentions a branch, a month or a release; one is about the rollback."""

    await index(manager, corpus)

    found = await retrieve(manager, "how does the rollback work", top_k=3)

    assert [p.filename for p in found] == ["meeting-2024-11-04.md"]


# ==========================================
# The boundary, which none of the above may become a way around
# ==========================================


@pytest.fixture
def two_roots(tmp_path):
    """A folder the user named and a folder they did not, holding byte-identical text.

    Identical content, so the two passages score identically and the only thing that can separate
    them is the boundary. That is the point: a scoring change that could promote the outside copy
    would have to make it score *better*, and nothing here lets it.
    """
    inside = tmp_path / "inside"
    outside = tmp_path / "outside"
    inside.mkdir()
    outside.mkdir()
    body = (
        "# Office network\n\n"
        "The printer in the corner office is at 192.168.1.45 and the reservation is in the router.\n"
    )
    (inside / "network.md").write_bytes(body.encode("utf-8"))
    (outside / "network.md").write_bytes(body.encode("utf-8"))
    return inside, outside


@pytest.mark.asyncio
async def test_an_out_of_root_document_is_not_retrieved_how_well_it_scores(manager, two_roots):
    inside, outside = two_roots
    await index(manager, inside, outside)

    scoped = await retrieve(manager, "printer ip address", root_paths=[inside])
    everything = await retrieve(manager, "printer ip address", root_paths=None)

    assert {p.source_path for p in scoped} == {resolved(inside / "network.md")}
    assert len(everything) == 1, "the two copies are identical, so one is dropped as a repeat"
    assert resolved(outside / "network.md") not in {p.source_path for p in everything}


@pytest.mark.asyncio
async def test_the_lower_floor_cannot_promote_an_out_of_root_document(manager, two_roots):
    """The specific thing a floor exception could break, so it is tested directly.

    The outside copy is given the 0.45 vector that the cross-script test above uses to get *inside*
    the door, and it still cannot come back - while its in-root twin, in the same query and the same
    call shape, does. That is what it means for `is_within_roots` to be applied before the score
    rather than after it.
    """
    inside, outside = two_roots
    await index(manager, inside, outside)
    await set_embedding(manager, "network.md", at_cosine(CROSS_SCRIPT, 0.45))

    scoped = await retrieve(manager, CROSS_SCRIPT, root_paths=[inside])
    everything = await retrieve(manager, CROSS_SCRIPT, root_paths=None)

    assert {p.source_path for p in scoped} == {resolved(inside / "network.md")}, (
        "the in-root copy has to come back, or this test proves nothing about the other one"
    )
    assert resolved(outside / "network.md") not in {p.source_path for p in everything}
    assert len(everything) == 1


@pytest.mark.asyncio
async def test_naming_no_root_is_not_a_way_to_ask_for_everything(manager, two_roots):
    """The other half of the boundary: `[]` is bounded by nothing, not bounded by everything."""

    _inside, outside = two_roots
    await index(manager, outside)

    assert await retrieve(manager, "printer ip address", root_paths=[]) == []