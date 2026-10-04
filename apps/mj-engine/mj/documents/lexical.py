r"""Token overlap for document passages, counted over content words only.

**This is deliberately a second copy of something `mj.memory.scorer` already has, and the reason is
a measured retrieval defect rather than a preference.** `calculate_lexical_overlap` counts every
token of two or more characters, so on the real pipeline a question about an unladen African
swallow's airspeed velocity scored 0.5 lexical overlap against a passage in `HANDOVER.md` on the
strength of `an`, `is`, `of`, `the` and `what` - five function words and nothing else - which was
0.20 of a 0.3261 total, enough to clear a 0.30 floor and put an unrelated passage in front of the
model. A score built on function words is a score on the shape of the language, not on the content
of either string.

The function is duplicated here instead of changing the shared one because the user asked for
memory retrieval's behaviour not to change, and `score_memory_relevance` weights the overlap at
0.20 of a five-term formula - changing the overlap underneath it silently re-ranks stored memories
for every user with no measurement behind it. Duplicating a scoring heuristic is a real cost and a
much smaller one than quietly changing a second subsystem's ranking. If the two ever need to agree,
that is a decision to make on purpose with both measured, not a side effect.

**The stopword lists are closed-class words only**, in three scripts the retriever actually sees:
English, Devanagari, and Hindi written in Latin script. Nothing here is a stemmer, a lemmatiser or
a thesaurus; a query word that is merely inflected still counts as a word. Quantifiers and numerals
are *not* on the lists: `north cost` has to keep scoring what it scores, and there was a measured
number for that which is worth being able to reproduce.

**The tokeniser adds the character ranges Python's `\w` leaves out, and that is a fix rather than a
portability note.** `\w` is Unicode-aware but excludes combining marks, so `\b\w{2,}\b` turned
`प्रिंटर` into `टर` and `पता` into `पत` on this interpreter: every vowel sign and every virama was
deleted before anything was compared. A Devanagari passage and a Devanagari query were mangled
identically and so happened to match, but a Devanagari query against anything else was being matched
on two-letter fragments, and two fragments collide far more often than two words do. `mj.memory.
scorer` still tokenises that way and still will; that is another reason the two functions are
separate rather than one function with a flag. The length floor of two characters is kept from the
shared version, so `192.168.1.45` produces the same three tokens it always did.
"""

from __future__ import annotations

import re

COMBINING_AND_INDIC_RANGES: str = (
    "̀-ͯ"  # combining diacritical marks, for accented Latin
    "ऀ-ॿ"  # Devanagari, which is what this corpus is asked in
    "᪰-᫿"  # combining marks, extended
    "᷀-᷿"  # combining marks, supplement
    "⃐-⃰"  # combining marks for symbols
)
"""The code points `\\w` does not match but that belong inside a word.

Written out as literal characters rather than escapes so the regex below reads as what it is. Every
range here is marks: no letters, no digits, nothing that starts a word on its own."""

TOKEN_RE = re.compile(f"[\\w{COMBINING_AND_INDIC_RANGES}]{{2,}}")
"""Two or more word characters or combining marks.

`\\w` rather than `[a-z]`: a Devanagari question asked of an English passage has to produce tokens,
or the lexical half of the blend is not merely uninformative but absent, and the floor stops
representing anything. Digits survive it too, which is what lets `192.168.1.45` find the printer."""

ENGLISH_STOPWORDS: frozenset[str] = frozenset(
    """
    a about above across after again against all almost alone along already also although always am
    among an and another any anybody anyhow anyone anything anyway anywhere are around as at away
    back be became because become becomes been before behind being below beside besides best better
    between beyond both but by came can cannot could did do does doing done down due during each
    either else enough even ever every everybody everyone everything everywhere except far few
    first for found from further get gets getting give given go goes going gone got had has have
    having he her here hers herself him himself his how however i if in inc into is it its itself
    just keep kept latter least less let like made make makes making may maybe me might
    mine more moreover most must my myself near neither never nevertheless next no nobody none
    nor not nothing now nowhere of off often on once only onto or other others otherwise ought
    our ours ourselves out over own per perhaps please put rather really said same say says see
    seem seemed seems several shall she should since so some somebody someone something sometimes
    somewhere still such take taken than that the their theirs them themselves then there therefore
    these they thing things this those though through throughout thus till to together too toward
    towards under until up upon us used very was way we well were what whatever when whenever
    where whereas wherever whether which while who whoever whom whose why will with within without
    would yet you your yours yourself yourselves
    """.split()
)
"""Closed-class English. Includes the interrogatives (`what`, `who`, `which`, `how`, `why`, `when`,
`where`) because they were carrying most of the false overlap: `Who won the 1966 FIFA World Cup
final and what was the score?` shares `and`, `the`, `was`, `what` with a passage about a release
schedule, and none of those four is evidence of anything.

**Quantifiers and numerals are deliberately absent** - `much`, `many`, `one`, `two` and their kind.
`how much does north cost to run` has to keep matching `north`, `cost` and `run` with a denominator
of four rather than one, and that number is measured and reproducible in
`mj.documents.retrieval`'s note on defect F5. A list that eats quantifiers changes a score that was
measured; this one does not."""

DEVANAGARI_STOPWORDS: frozenset[str] = frozenset(
    """
    का की के को में से पर और या है हैं हो होता होती होगा होने था थी थे यह वह ये वे इस उस इन उन एक
    नहीं ना तो ही कि जो क्या कितना कितनी कितने कौन कौनसा कौनसी कब कहाँ कैसे क्यों सा सी मेरा मेरी मेरे
    हमारा हमारी हमारे आपका आपकी लिए साथ बाद पहले तक कुछ सब दोनों उसके इसके उनके वाला वाली वाले जैसे
    """.split()
)
"""Closed-class Hindi in Devanagari: case, postpositions, copulas, interrogatives, pronouns.

`चल` and `रहा` are deliberately *absent*. They are participles, they carry meaning, and a query
like `कौन सा महीना चल रहा है` should be able to match a passage that says what is running."""

ROMANISED_HINDI_STOPWORDS: frozenset[str] = frozenset(
    """
    hai hain ho hoon tha thi the hota hoti hone tha thahe ka ki ke ko k ka ki ke se par aur ya
    yeh yeh yah vah ye ve is us in un ek nahi nahin na to hi ki jo kaun kaunsa kaunsi kitna
    kitni kitne kya kab kahan kyun kyun kaise mera meri mere hamara hamari hamare tumhara aapka
    aapki iska uska inka unka liye saath baad pehle tak kuch sab dono jaise
    """.split()
)
"""Hindi in Latin script, which is what a Hinglish query is.

This matters because Hinglish queries are *not* only cross-script queries. `gym membership ka
monthly charge kitna hai` shares `membership`, `monthly` and `charge` with the passage that answers
it, and counting `ka` and `hai` against it inflates the same evidence the content words already
provide."""

STOPWORDS: frozenset[str] = ENGLISH_STOPWORDS | DEVANAGARI_STOPWORDS | ROMANISED_HINDI_STOPWORDS
"""Every function word the retriever knows about, in one set. Union, not a mapping: a token is a
function word or it is not, and which script it came from does not change what it can evidence."""


def content_tokens(text: str) -> set[str]:
    """The lowercased tokens of `text` that are not function words.

    Empty for a string with nothing but function words, which the caller has to treat as "no
    lexical evidence" rather than as "everything matched" - see `lexical_overlap`.
    """
    return set(TOKEN_RE.findall(text.lower())) - STOPWORDS


def lexical_overlap(query_tokens: frozenset[str] | set[str], passage: str) -> float:
    """Fraction of the query's content words the passage contains, in [0.0, 1.0].

    `query_tokens` is passed in rather than the query string because the caller tokenises the query
    once per question and this runs once per passage; on a 130-passage corpus that is the difference
    between 130 tokenisations of the query and one.

    Zero for a query with no content words at all. A query of pure function words has nothing to
    overlap with, and returning 1.0 because every token matched would make `the of and` the most
    effective query a user could type.
    """
    if not query_tokens:
        return 0.0
    return len(query_tokens.intersection(content_tokens(passage))) / len(query_tokens)


def content_lexical_overlap(query: str, passage: str) -> float:
    """`lexical_overlap` for a caller that has not already tokenised the query."""
    return lexical_overlap(content_tokens(query), passage)