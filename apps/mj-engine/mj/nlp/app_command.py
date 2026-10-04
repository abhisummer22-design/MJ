"""Whether a message asks for something to be done to an application, or only mentions one.

One predicate, for one question, in one place.

An entity says a thing was *mentioned*. It does not say the user asked to do it to that thing, and
an application alias is ordinary English as often as it is a program: "word", "excel", "terminal",
"paint", "calculator", "cmd" and "settings" are all in `EntityNormalizer.APP_MAP`, and all of them
are words people use for other things. Reading the presence of an `EntityType.APPLICATION` as
evidence of intent sent every document question that happened to contain one to the launcher, and
the turn never reached the model - so it could never be answered.

So the rule is stated once, here, and asked the same way by both callers:

* `mj.reasoning.analyzer` asks it to decide whether a turn is a system action at all. Getting this
  wrong there does not merely pick the wrong tool, it decides whether the model is consulted: the
  chat route only generates an answer when the turn completed with no task attached.
* `mj.agent.controller` asks it to choose between launching, closing and naming. Getting this wrong
  there opens or closes a program the user never mentioned.

These are the same question, so they are one function. Two copies of a hand-written verb list is
the failure mode this file exists to prevent: `741b1eb` fixed the controller's copy and left the
analyzer's, and the defect survived in the half that was not looked at.

Why here, and not in the controller: `mj.agent.controller` imports `mj.reasoning.analyzer` (through
`mj.reasoning.engine`), so an analyzer that imported the predicate back would be a cycle - measured,
not assumed, and it fails at import time in both orders. `mj.nlp` sits below both and is already
the home of the same shape of question: `mj.nlp.command_matcher.is_clear_chat_command` is a pure
text predicate imported by exactly these two callers. This module is that precedent, applied to
applications.
"""

from dataclasses import dataclass
from typing import Any

from mj.entities.models import EntityType


@dataclass(frozen=True)
class AppCommand:
    """The shape of a command that acts on an application, in both word orders MJ hears.

    `head` is a verb a command puts *first* ("open Word", "launch chrome"); `tail` is a phrase it
    puts *last* ("chrome kholo", "notepad band karo"). English is verb-first and Hinglish is
    verb-final, and a router that only knew one of them would have to be taught the other as a
    special case each time.
    """

    head: frozenset[str]
    tail: tuple[str, ...]


LAUNCH_COMMAND = AppCommand(
    head=frozenset({"open", "launch", "start", "run"}),
    tail=(
        "kholo",
        "khol do",
        "khol de",
        "chalu karo",
        "chalu kardo",
        "chala do",
        "chalao",
        # "notepad open karo" is the same command as "open notepad" with the English verb moved to the
        # end, which is what "notepad open karo" is. It used to work only because "open" happened to
        # appear somewhere in the sentence, so reading the verb's position correctly means spelling
        # out the suffixed form rather than losing it.
        "open karo",
        "open kardo",
        "launch karo",
        "start karo",
        "run karo",
    ),
)
"""Words that actually ask for an application to be started."""

CLOSE_COMMAND = AppCommand(
    head=frozenset({"close", "quit", "exit"}),
    tail=("band karo", "band kar do", "bandh karo", "bandh kar do", "band kar", "bandh kar"),
)
"""Words that ask for an application to be closed - the opposite of the above."""

FILLER_TOKENS = frozenset(
    {"please", "pls", "kindly", "hey", "hi", "hello", "mj", "ok", "okay", "now", "just"}
)
"""Words that carry no intent, dropped before a message is read as a command.

Closed class on purpose: this is a shape test, not a vocabulary of phrasings, so it does not need a new
entry every time a user is polite in a new way - an unrecognised word simply keeps the message from
looking like a bare command, which is the safe direction for a message that opens programs.
"""

_HEAD_PREAMBLES = (("can", "you"), ("could", "you"), ("would", "you"), ("will", "you"))
"""Politeness a command can be wrapped in without ceasing to be one: "can you open word"."""

_PUNCTUATION = ".,!?;:'\"`()[]{}<>*_-/\\"

_FILE_ENTITY_TYPES = frozenset({EntityType.FILE, EntityType.PATH})
"""The entity types that name a place on disk rather than a program."""


def words(text: str) -> list[str]:
    """The message as lower-case word tokens, punctuation removed."""
    return text.lower().translate(str.maketrans({c: " " for c in _PUNCTUATION})).split()


def _ends_with_phrase(tokens: list[str], phrase: str) -> bool:
    """Whether `tokens` end with `phrase` as whole words.

    `"band karo" in "notepad band karo"` is the test this replaces, and it also fires on "notepad band
    karona". Ending on the phrase is what makes a message the command rather than a mention of one.
    """
    parts = phrase.split()
    if len(tokens) < len(parts):
        return False
    return tokens[-len(parts) :] == parts


def named_application(resolved_req: Any) -> tuple[str, frozenset[str]]:
    """The application the user named, and every token any of its entities were spelled with.

    Typed on purpose. `_first_entity` returns the first entity of *any* kind, so a message naming a
    file handed the launcher a filename: "Open C:\\Users\\me\\gym-membership.txt" resolved an
    application called "gym-membership.txt" and then failed to find it in the catalogue, and
    "Downloads kholo" tried to launch a program called "Downloads". Only an APPLICATION entity can be
    the object of an application command.

    Both the canonical name and the matched text are collected, because they are not the same tokens.
    "cmd" normalises to "Command Prompt", so comparing the message against the name alone would stop
    `cmd` from counting as naming anything; and "google chrome" yields an entity for "chrome" and
    another for "google chrome", so either spelling has to be recognised.
    """
    name = ""
    spellings: set[str] = set()
    for entity in getattr(resolved_req, "entities", None) or []:
        if getattr(entity, "entity_type", None) != EntityType.APPLICATION:
            continue
        value = str(getattr(entity, "normalized_value", "") or "")
        if value and not name:
            name = value
        for part in (value, getattr(entity, "source_text", "") or ""):
            spellings.update(token for token in words(str(part)) if token not in FILLER_TOKENS)
    return name, frozenset(spellings)


RESOURCE_SUBJECT_WORDS = ("ram", "memory", "cpu", "usage", "use kar raha")
"""Words that make a sentence a question about what a process is consuming.

One list, asked twice: `mj.reasoning.analyzer` uses it to decide the turn is a system action about a
running program rather than something to be said, and `AgentController._resolve_tool_and_args` uses
it to pick `system.process_monitor` over a launch. Both questions are the same one, and the analyzer
needs the answer for a sentence that names no application verb at all - "chrome kitni memory le raha
hai" asks for a number MJ can measure, which is a different kind of request from asking what the word
"chrome" means, and not one a list of application names could ever have separated.
"""


def asks_about_application_resources(text: str, resolved_req: Any) -> bool:
    """Whether `text` asks what a named application is using, rather than asking it to do anything.

    This is the other half of what an application entity can mean. An entity says a program was
    mentioned; that alone is not a request to launch it or to close it, which is what
    `commands_an_application` is for. It *is* enough to make "how much is Chrome using" a request the
    machine can answer, because there is a thing on the machine to measure.

    Both halves are needed and they are different questions. Without the first, this sentence tried to
    launch Chrome. Without the second, it reached the model, which has no way to know what Chrome is
    using and will say something plausible instead.
    """
    lowered = text.lower()
    return bool(named_application(resolved_req)[0]) and any(
        word in lowered for word in RESOURCE_SUBJECT_WORDS
    )


_CLAUSE_DELIMITERS = frozenset(",;:!?'\")]}><")
"""Characters that end one word of a sentence and begin the next."""


def _delimits_a_word(text: str, index: int) -> bool:
    """Whether the character at `index` stands between two words rather than inside one.

    Inside one means the opposite: a letter or digit, or any of the characters a filename or a
    compound is built from. `-`, `_`, `/` and `\\` are here for `word-document.txt` and `C:/...`;
    a full stop is here for `excel.csv`.

    A full stop is the one that needs the sentence it ends to be looked at, because it is both. In
    "open word." it closes the request and the application is what is being named; in "open excel.csv"
    it opens an extension and the application is a segment of a filename. Nothing after it and no
    letter after it is the difference, so that is what is checked.
    """
    if index < 0 or index >= len(text):
        # -1 is the character *before* the text, and `text[-1]` is the last one: without this a match
        # at the very start of a message was read as though something followed it.
        return True
    char = text[index]
    if char.isspace() or char in _CLAUSE_DELIMITERS:
        return True
    if char == ".":
        return index + 1 >= len(text) or text[index + 1].isspace()
    return False


def mentions_a_program(text: str, spelling: str) -> bool:
    """Whether `text` names `spelling` as a word of its own, rather than as part of a longer name.

    "open sales-excel.csv" produces `APPLICATION 'Excel'` matched on the "excel" in the middle of the
    filename, and "open chrome-notes.md" produces `APPLICATION 'Chrome'` the same way. The launcher
    resolves its argument against a catalogue of programs, so the request went out to open Excel
    instead of the file.

    The whole-word tests above cannot see it: `-` and `.` are stripped as punctuation before
    tokenising, so "word" arrives as its own token and every test downstream of that passes. The
    distinction is only visible in the raw text, where the characters on either side of the match say
    whether it is a word or a fragment - which is what this looks at, rather than a list of file
    extensions that would have to be taught a new one whenever a new format appeared.
    """
    if not spelling:
        return False
    lowered = text.lower()
    needle = spelling.lower()
    start = lowered.find(needle)
    while start >= 0:
        end = start + len(needle)
        if _delimits_a_word(lowered, start - 1) and _delimits_a_word(lowered, end):
            return True
        start = lowered.find(needle, start + 1)
    return False


def _application_is_only_a_filename(resolved_req: Any) -> bool:
    """Whether every application entity the extractor found is a piece of a filename.

    Kept as a second opinion on the same fact rather than the only one, because the two disagree on
    real sentences: "open word-document.txt" carries both `FILE 'word-document.txt'` and
    `APPLICATION 'Word'`, while "open sales-excel.csv" carries only the application match, the
    extractor's file pattern having found no path, a dot-name or an extension in it. Either signal on
    its own leaves half the filenames launching a program, so a match has to survive both.

    Every match must be inside a file for this to hold. "open notes.txt in word" names a file and an
    application, and the application is not part of the filename - so the request to open Word is
    still a request, and is left alone.
    """
    entities = getattr(resolved_req, "entities", None) or []
    app_matches = [
        str(getattr(e, "source_text", "") or "").lower()
        for e in entities
        if getattr(e, "entity_type", None) == EntityType.APPLICATION
    ]
    if not app_matches:
        return False
    filenames = [
        str(getattr(e, "source_text", "") or "").lower()
        for e in entities
        if getattr(e, "entity_type", None) in _FILE_ENTITY_TYPES
    ]
    if not filenames:
        return False
    return all(any(match in filename for filename in filenames) for match in app_matches)


def application_command(text: str, resolved_req: Any, command: AppCommand) -> str:
    """The application `text` commands, or "" when it only mentions one.

    One predicate for the whole cascade, because the two ways this used to go wrong were two separate
    substring tests - the verb anywhere in the sentence, and the alias anywhere in the sentence - and
    each hid the other's failure:

    * `any(verb in text.lower() ...)` read "refuse to **open** the csv" as a request to open something,
      because "open" is a substring of the sentence rather than a word commanding its object.
    * `target_capability == APPLICATION_CONTROL` is where every unmatched sentence ends up
      (`resolve_system_target_capability` defaults to it), so a sentence that merely *mentions* Word,
      Excel, Terminal or PowerShell tried to launch or close it. That is how "how many words are in
      this document" became a request to launch Microsoft Word, and "how do I close a Terminal tab
      permanently?" became a request to close the user's terminal.

    So: the verb must be a whole word in command position - first for English ("open Word"), last for
    the verb-final Hinglish forms ("chrome kholo") - and the object must be an APPLICATION entity that
    is not part of a filename. A question, a filename and a quoted phrase are none of those things.
    """
    name, spellings = named_application(resolved_req)
    if not name:
        return ""
    if _application_is_only_a_filename(resolved_req):
        return ""
    # The entity extractor already told us this is a file; this is the other half, for the filenames
    # it did not recognise as files. Together they are the statement "this sentence names a file, not
    # a program", which is what the whole rest of this function is trying to hear.
    if not any(mentions_a_program(text, spelling) for spelling in spellings):
        return ""
    tokens = words(text)
    if not tokens or not spellings:
        return ""
    if not any(token in spellings for token in tokens):
        return ""

    index = 0
    while index < len(tokens) - 1 and tokens[index] in FILLER_TOKENS:
        index += 1
    for preamble in _HEAD_PREAMBLES:
        if tuple(tokens[index : index + len(preamble)]) == preamble:
            index += len(preamble)
            while index < len(tokens) - 1 and tokens[index] in FILLER_TOKENS:
                index += 1
            break
    if index < len(tokens) - 1 and tokens[index] in command.head:
        return name

    if any(_ends_with_phrase(tokens, phrase) for phrase in command.tail):
        return name
    return ""


def is_bare_application_name(text: str, spellings: frozenset[str]) -> bool:
    """Whether the message is nothing but the application's name, politely.

    "chrome", "cmd", "notepad please", "google chrome" - a message with no other content is a request
    to open what it names, which is how this router has always treated it and what
    `test_a_bare_app_name_still_launches` pins. "how many words are in this document" mentions an app
    and asks something else; this is the whole difference between the two.
    """
    if not spellings:
        return False
    said = [token for token in words(text) if token not in FILLER_TOKENS]
    return bool(said) and all(token in spellings for token in said)


def commands_an_application(text: str, resolved_req: Any) -> str:
    """The application `text` commands in any way MJ accepts one, or "" when it only mentions one.

    The single question the analyzer asks before treating a turn as a system action, and the single
    answer the controller's cascade acts on. It answers "open it", "close it" and "it, and nothing
    else" because the controller treats all three as an application command, and a predicate that
    answered only some of them would let the two disagree on the very messages that most need them
    to agree - a bare app name classified as conversation by one and as a launch by the other reaches
    the model instead of opening Notepad.
    """
    name, spellings = named_application(resolved_req)
    if not name or _application_is_only_a_filename(resolved_req):
        return ""
    if not any(mentions_a_program(text, spelling) for spelling in spellings):
        return ""
    if application_command(text, resolved_req, LAUNCH_COMMAND):
        return name
    if application_command(text, resolved_req, CLOSE_COMMAND):
        return name
    if is_bare_application_name(text, spellings):
        return name
    return ""


__all__ = [
    "CLOSE_COMMAND",
    "FILLER_TOKENS",
    "LAUNCH_COMMAND",
    "RESOURCE_SUBJECT_WORDS",
    "AppCommand",
    "application_command",
    "asks_about_application_resources",
    "commands_an_application",
    "is_bare_application_name",
    "mentions_a_program",
    "named_application",
    "words",
]