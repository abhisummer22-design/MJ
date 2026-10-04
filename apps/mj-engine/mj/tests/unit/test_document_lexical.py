"""The documents-local lexical term: content words only, and why the shared one was not changed.

Every test here fails without `mj/documents/lexical.py`. That is inherent - the module is the fix -
so the tests that carry the weight are in `test_document_retrieval_quality.py`, which exercises the
same behaviour through `DocumentRetriever.retrieve` and fails on an assertion rather than on an
import. What is worth pinning here is the *shape* of the term, because the failure it prevents is a
silent one: a stopword list that quietly grows a content word stops matching a passage that says it.

The measurements behind it, on a 132-passage corpus and the real local model, are recorded in
`mj.documents.lexical` and `mj.documents.retrieval`. The short version: `What is the airspeed
velocity of an unladen African swallow?` scored 0.3496 against `python-notes.md` before this, on five
function words and no content word at all.
"""

from __future__ import annotations

import re

import pytest

from mj.documents.lexical import (
    DEVANAGARI_STOPWORDS,
    ENGLISH_STOPWORDS,
    ROMANISED_HINDI_STOPWORDS,
    STOPWORDS,
    TOKEN_RE,
    content_lexical_overlap,
    content_tokens,
    lexical_overlap,
)
from mj.memory.scorer import calculate_lexical_overlap

FUNCTION_WORD_ONLY = [
    "What is the airspeed velocity of an unladen African swallow?",
    "Who won the 1966 FIFA World Cup final and what was the score?",
    "what is the capital of Peru",
    "how much does a mortgage cost in Dublin",
]


def test_function_words_alone_overlap_with_nothing():
    """The measured defect, at the size it was measured.

    Every one of these questions shares only `the`/`is`/`of`/`what` with an English passage about
    something else entirely, and each of them scored above the floor before this module existed.
    """
    passage = (
        "The printer in the corner office is at 192.168.1.45 and the reservation is in the router. "
        "The wireless network is called MJ-Home and the password is printed on the sticker."
    )

    for query in FUNCTION_WORD_ONLY:
        assert content_lexical_overlap(query, passage) == 0.0, query
        # The shared helper still counts them, which is the difference between the two functions.
        assert calculate_lexical_overlap(query, passage) > 0.0, query


def test_a_content_word_is_still_counted():
    passage = "The office printer is at 192.168.1.45 and it is reserved in the router."

    assert content_lexical_overlap("printer ip address", passage) == pytest.approx(1 / 3)
    assert content_lexical_overlap("what is the printer", passage) == pytest.approx(1.0)


def test_the_denominator_is_the_queries_content_words_not_all_its_words():
    """`north cost` has to score what it scores, and a measured number is worth being able to repeat.

    Before, `how much does north cost to run` had seven tokens and matched all seven. Now it has four
    and still matches all four, because `how`, `does` and `to` are the ones that left - and the
    quantified nouns `much` and `cost` are deliberately not on the stopword list.
    """
    passage = "How much does north cost to run: 780 thousand euro for the quarter."

    assert content_lexical_overlap("how much does north cost to run", passage) == pytest.approx(1.0)
    assert content_tokens("how much does north cost to run") == {"much", "north", "cost", "run"}


def test_digits_survive_the_tokeniser():
    """`192.168.1.45` finding the printer is a real query, and an ASCII word splitter loses it."""

    assert content_lexical_overlap("192.168.1.45", "The printer is at 192.168.1.45.") == pytest.approx(1.0)
    assert content_tokens("192.168.1.45") == {"192", "168", "45"}


def test_devanagari_and_latin_both_tokenise():
    """A Devanagari question has to produce tokens at all.

    With an ASCII-only tokeniser the lexical half of the blend is not merely uninformative for a
    cross-script query, it is absent, and the floor stops meaning anything.
    """

    assert TOKEN_RE.findall("प्रिंटर आईपी पता") == ["प्रिंटर", "आईपी", "पता"]
    assert content_tokens("प्रिंटर का आईपी पता क्या है") == {"प्रिंटर", "आईपी", "पता"}


def test_a_hinglish_query_loses_its_function_words_too():
    """Hinglish is not only a cross-script problem: the query can share content words *and* filler."""

    passage = "The monthly charge is 42 euro, taken on the third of each month."

    # Content words in the query: gym, membership, monthly, charge. `ka`, `kitna` and `hai` leave.
    # Shared with the passage: monthly, charge.
    assert content_lexical_overlap("gym membership ka monthly charge kitna hai", passage) == pytest.approx(2 / 4)
    assert calculate_lexical_overlap("gym membership ka monthly charge kitna hai", passage) == pytest.approx(2 / 7)


def test_a_query_of_nothing_but_function_words_scores_zero_not_one():
    """Otherwise `the of and` would be the most effective query a user could type."""

    assert content_tokens("the of and the is a to in it") == set()
    assert content_lexical_overlap("the of and the is a to in it", "the printer is in the office") == 0.0
    assert lexical_overlap(frozenset(), "the printer is in the office") == 0.0


def test_an_empty_passage_scores_zero():
    assert content_lexical_overlap("printer", "") == 0.0
    assert content_lexical_overlap("", "printer") == 0.0


def test_the_two_caller_shapes_agree():
    """`lexical_overlap` takes precomputed query tokens for speed; the convenience form must match."""

    query = "how much does the printer charge for ink"
    passage = "The printer ink costs 188 euro for a full set."
    tokens = content_tokens(query)

    assert lexical_overlap(tokens, passage) == content_lexical_overlap(query, passage)


def test_the_lists_are_closed_class_words_only():
    """Every entry is a word that cannot be the thing being asked about.

    Numerals and English quantifiers are absent on purpose (`north cost` above), and the Devanagari
    list excludes participles like `चल` and `रहा`, which carry meaning and which a query such as
    `कौन सा महीना चल रहा है` should be able to match. The Hinglish interrogatives are on the list
    because `kitne ka hai` is the Hinglish spelling of "how much", which is what the English list
    treats `how much` as.
    """
    assert {"the", "is", "of", "and", "was", "what", "who", "how"} <= ENGLISH_STOPWORDS
    assert {"much", "cost", "north", "run", "two", "one"} & ENGLISH_STOPWORDS == set()
    assert {"का", "की", "है", "क्या", "कौन"} <= DEVANAGARI_STOPWORDS
    assert {"चल", "रहा", "दो"} & DEVANAGARI_STOPWORDS == set()
    assert {"ka", "ki", "hai", "kya", "kaun", "kitna", "kitne"} <= ROMANISED_HINDI_STOPWORDS
    assert {"gym", "membership", "monthly", "charge"} & ROMANISED_HINDI_STOPWORDS == set()
    assert STOPWORDS == ENGLISH_STOPWORDS | DEVANAGARI_STOPWORDS | ROMANISED_HINDI_STOPWORDS


def test_devanagari_tokens_are_not_stripped_of_their_vowel_signs():
    """`\\b\\w{2,}\\b` deletes every matra, and that is what the shared tokeniser still does.

    On this interpreter the old pattern reduces `प्रिंटर` to `टर` and `पता` to `पत`. A query and a
    passage in the same script survive that by being mangled identically; a cross-script comparison
    is then made on fragments, and fragments collide. `mj.memory.scorer` is pinned below to prove its
    own behaviour is untouched, not corrected.
    """
    assert re.findall(r"\b\w{2,}\b", "प्रिंटर पता") == ["टर", "पत"]

    assert TOKEN_RE.findall("प्रिंटर पता") == ["प्रिंटर", "पता"]
    assert content_tokens("नॉर्थसाइड फिटनेस") == {"नॉर्थसाइड", "फिटनेस"}


def test_the_memory_scorer_is_left_exactly_as_it_was():
    """The whole reason this is a second function rather than a change to the shared one.

    `score_memory_relevance` weights the overlap at 0.20 of a five-term formula over stored memories.
    Making it count content words would re-rank every stored memory in every install with no
    measurement behind it, and the user asked for memory behaviour not to change. If this assertion
    ever fails, a change was made that silently re-ranks the memory system.
    """
    passage = "the printer is in the office and the office is on the second floor"

    assert calculate_lexical_overlap("What is the office address?", passage) > 0.0
    # And it keeps giving a non-zero score to a question with no content word in common, which is the
    # behaviour documents retrieval no longer wants and memory retrieval still has.
    assert calculate_lexical_overlap("What is the airspeed?", passage) > 0.0
    assert content_lexical_overlap("What is the airspeed?", passage) == 0.0