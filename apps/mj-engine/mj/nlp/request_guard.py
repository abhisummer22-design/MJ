"""Is this input a request at all?

A live session sent MJ the strings "S", "a", "h", "df", "sdf", "asd", "hlw", "HLE", "ssss" and "hhl".
MJ told the user, correctly, that each was too short to be a request - and then answered "df" by
launching Notepad. Nothing in the pipeline had a way to say "that is not a request": the only
length validation in the whole NLP layer was `NormalizedInput.raw_text`'s `min_length=1`, so a
single keystroke was as acceptable as a sentence, and the tool catalogue was one model call away
from all of it.

So the test here is not "is this string on a list of things people have typed before" - that would
only be a longer version of the same guesswork, and it would need a new entry for every typo. It is
the question a user would answer if asked: *could this plausibly be something to do?*

A lone token of one to three characters can only be a request if it is a **word MJ already knows** -
an app name, a command verb, a Hinglish or Devanagari marker from its own vocabulary, a number, or
one of the handful of closed-class answers a person gives to a question. Anything else in that band
is a slip of the keyboard, and this module says so.

Three properties the rest of the system depends on:

* **It recognises, it does not match.** A token is accepted only if it is *in* the vocabulary. So a
  typo of a real command ("lok" for "look", "chm" for "cmd") is a miss, not a near-miss to be
  completed: nothing here ever guesses which command was meant. A mistyped command should be a
  question, not a wrong action.
* **It never blocks what it is unsure about.** Only a *single* token of fewer than
  `MIN_REQUEST_CHARACTERS` typed characters is ever suspect, plus the one keystroke and the mashed-key
  cases, which are mistakes by construction. A short phrase ("ha ji", "run it") is two words and
  passes. A long word passes whatever it is. So does a bare number, punctuation on its own, and a
  token written in a script MJ's own router has no vocabulary for. Every one of those keeps today's
  behaviour, because a guard that refuses more than it can justify is worse than the bug.
* **It decides nothing.** This returns one boolean and words one line. It never names a tool, never
  routes, never calls anything. `AgentController` refuses to plan a task and `LLMTurnRunner` refuses
  to open a turn, and the user gets `NOT_A_REQUEST_REPLY` - one line, because the model's own
  multi-line "please write a full sentence" lecture repeated across a session is what this replaces.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from mj.entities.normalizer import EntityNormalizer
from mj.nlp.constants import (
    CONVERSATIONAL_PHRASES,
    EN_COMMAND_VERBS,
    EN_QUESTION_STARTERS,
    HI_COMMAND_MARKERS,
    HI_QUESTION_MARKERS,
    HINGLISH_VOCABULARY,
)

MIN_REQUEST_CHARACTERS: Final[int] = 4
"""Below this many letters or digits, a lone token has to be recognised before it is acted on.

Four is the shortest length at which MJ's own vocabulary starts to do the work: every one of its
command verbs and question words is at least four characters ("kholo", "band", "batao", "kam karo"
as two words), and nothing a person means when they type has to be shorter to be understood. The
band this closes is 1-3 characters, which is exactly where a mistyped key lands.
"""

NOT_A_REQUEST_REPLY: Final[str] = "I did not catch a request in that - tell me what you want done."
"""The whole reply when input is not a request. One line on purpose: see the module docstring."""

_ROUTER_SCRIPT: Final[re.Pattern[str]] = re.compile(r"[A-Za-z\u0900-\u097F]")
"""Latin and Devanagari - the two scripts `mj.nlp.language.LanguageDetector` reads.

A short token in any other script is left alone: MJ has no words for it, so the guard cannot say
whether it is a request, and refusing would be guessing.
"""

_MARK_CATEGORIES: Final[frozenset[str]] = frozenset({"Mn", "Mc", "Me"})
"""Unicode combining-mark categories.

A Devanagari vowel sign is its own code point but is not a letter - "हाँ" is three code points and
`str.isalnum()` calls one of them a character. Counting letters alone would make every one-syllable
Hindi word look like a single keystroke and refuse "ना" along with "a", so marks count towards the
length of what was typed, in `_typed_length` and so in every decision that turns on length.
"""

_WHITESPACE: Final[re.Pattern[str]] = re.compile(r"\s+")

_NUMBER: Final[re.Pattern[str]] = re.compile(r"^[+-]?\d+(?:[.,]\d+)?%?$")
"""A bare number, which is an answer to "volume kitna?" and "brightness?" and is always meaningful."""

_ANSWERS: Final[frozenset[str]] = frozenset(
    {
        # A closed grammatical class, not open vocabulary: these are the words a person uses to
        # answer a question, so a bare one is a reply however short. Both scripts, and the two
        # spellings of "no" that Hinglish uses interchangeably. No single letters - see
        # `_single_keystroke`, which refuses those before any of this is consulted.
        "ok", "okay", "yes", "yeah", "yep", "yup", "sure", "right", "correct",
        "no", "nah", "nope", "not", "never", "ho", "haa", "haan", "ha", "han", "mat",
        "na", "nahi", "nahin", "nhi", "ruk", "roko", "chodo",
        "हाँ", "हां", "सही", "ठीक", "जी",
        "ना", "नहीं", "नही", "मत", "रुको", "रोको", "छोड़ो",
    }
)
"""Words with no content of their own to be short about. Recognised, never routed: this set grants
permission to answer, not to act."""

_SHORT_ROUTER_WORDS: Final[frozenset[str]] = frozenset(
    {
        "ls", "dir",  # see the note below
        "up", "down",  # `_resolve_tool_and_args`'s increase/decrease test words
        "cd", "pwd", "rm", "cp", "mv", "cat", "echo", "exit", "quit", "help",
    }
)
"""Short words the project uses but does not carry in a vocabulary set.

`ls`/`dir` and their neighbours are here for honesty, not capability: nothing in `AgentController`'s
cascade or the tool registry routes them, so today they only ever reach the model as ordinary text.
Keeping them recognised means they keep that behaviour instead of meeting this guard. `up`/`down`
*are* real - `_resolve_tool_and_args` reads them as volume and brightness increase/decrease, in a
sentence long enough to pass anyway, and a bare one deserves the same answer rather than a refusal.
"""


def _key(word: str) -> str:
    """The form a token is looked up by, and the form every vocabulary entry is stored in.

    Input is compared after NFKC and casefold, so the dictionaries have to be put through the same
    pair or a spelling that only differs by composition or case is silently not recognised.
    """
    return unicodedata.normalize("NFKC", word).casefold().strip()


_ROUTER_VOCABULARY: Final[frozenset[str]] = frozenset(
    _key(word)
    for group in (
        CONVERSATIONAL_PHRASES,
        EN_COMMAND_VERBS,
        EN_QUESTION_STARTERS,
        HI_COMMAND_MARKERS,
        HI_QUESTION_MARKERS,
        HINGLISH_VOCABULARY,
        EntityNormalizer.APP_MAP,
        EntityNormalizer.WEBSITE_MAP,
        EntityNormalizer.FOLDER_MAP,
    )
    for word in group
)
"""Every word MJ's own router recognises, read from the dictionaries it routes with rather than
copied here, so a word added to any of them is recognised by the guard on the next run."""

RECOGNISED_SHORT_INPUTS: Final[frozenset[str]] = frozenset(
    _key(word) for word in _ANSWERS | _SHORT_ROUTER_WORDS | _ROUTER_VOCABULARY
)
"""Everything a lone short token may be. Exported so a test can walk the real vocabulary and check
that no entry of three characters or fewer is refused by accident."""


def _typed_length(token: str) -> int:
    """How much of `token` a person typed: letters, digits and combining marks, not punctuation.

    "df?" and "df" are the same two keystrokes, and a Hindi word is not shorter than it looks - a
    vowel sign is a code point of its own, so counting letters alone would call "ना" one character.
    """
    return sum(
        1
        for char in token
        if char.isalnum() or unicodedata.category(char) in _MARK_CATEGORIES
    )


def _letters_and_digits(token: str) -> list[str]:
    """The letters and digits of `token`, ignoring marks and punctuation."""
    return [char for char in token if char.isalnum()]


def _single_keystroke(token: str) -> bool:
    """Whether `token` is one typed character - one key, pressed once.

    Counted with `_typed_length`, not with letters alone. "हाँ" is three code points of which one
    is a letter, so a letters-only test calls every one-syllable Hindi word a single keystroke and
    refuses "ना" along with "a".
    """
    return _typed_length(token) == 1


def _key_mashed(token: str) -> bool:
    """Whether every letter and digit of `token` is the same character, repeated.

    A held-down key, not a word. "ssss" and "hhhh" were two of the ten strings the session that
    needed this guard produced, and no command, app or answer in any script is one letter typed
    four times, so this costs nothing that a person meant to say.
    """
    letters = _letters_and_digits(token)
    return len(letters) >= 2 and len(set(letters)) == 1


def is_meaningful_request(text: str | None) -> bool:
    """Whether `text` could plausibly be a request, and so may reach tool dispatch.

    False means "do not act on this": the caller answers with `NOT_A_REQUEST_REPLY` and stops. True
    means "no opinion" - carry on with whatever MJ would otherwise have done, tool catalogue included.
    """
    if text is None:
        return False
    clean = unicodedata.normalize("NFKC", text).strip()
    if not clean:
        return False

    tokens = [token for token in _WHITESPACE.split(clean) if token]
    if len(tokens) != 1:
        # Two or more words: the user wrote a phrase, however short. "ha ji" and "run it" are
        # requests; nothing here is in a position to say otherwise.
        return True

    token = tokens[0]
    if not _letters_and_digits(token):
        # Punctuation and nothing else - "!", "?", "...". There is no word here to judge, and the
        # model can answer however a person means it, which is what happens today.
        return True
    if _NUMBER.match(token):
        return True
    if _single_keystroke(token):
        # One key, pressed once, is never a request. "a" and "S" were two of the strings in the
        # session this guard exists for, and no word in any script MJ reads asks for something in
        # one keystroke - so this is stated here rather than left to set membership, which would
        # make it true by accident and quietly untrue the day someone added a one-letter entry.
        return False
    if _key_mashed(token):
        return False
    if _typed_length(token) >= MIN_REQUEST_CHARACTERS:
        return True
    if not _ROUTER_SCRIPT.search(token):
        return True  # a script with no vocabulary here: the model is a better judge than this guard
    return _key(token) in RECOGNISED_SHORT_INPUTS
