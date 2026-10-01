"""Rule-based extractor for identifying explicit user memory statements."""

import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from mj.domain.enums import MemoryCategory
from mj.memory.models import MemoryCandidate, MemorySource
from mj.nlp.classifier import UtteranceClassifier
from mj.nlp.language import LanguageDetector

# Words people put in front of the request itself: "please remember ...", "MJ, yaad rakho ...",
# "can you remember ...".
_LEAD_IN = (
    r"(?:(?:(?:please|pls|plz|hey|hi|hello|ok|okay|mj|ji|aur|toh)[\s,]+)"
    r"|(?:(?:can|could|will|would)\s+you\s+(?:please\s+)?))*"
)

# "Keep this" as Hindi speakers word it, in Roman script and in Devanagari: a transcript of spoken Hindi can come
# back in either. Devanagari vowel signs are not \w to Python's re, so nothing built from these relies on \b or \w.
_ROMAN_KEEP = (
    r"yaad\s+(?:rakh(?:na|no|o|iye|ie|ein|en|e)|rakh\s*(?:lo|lena|le)|kar\s+(?:lo|lena))"
    r"|(?:remember|note)\s+(?:kar\s+(?:lo|lena|le)|karo|karna|kariye|kijiye)"
)
_DEVANAGARI_KEEP = (
    r"याद\s+(?:रख(?:ना|ो|िए|िये|ें|े)|रख\s*(?:लो|लेना|ले)|कर\s+(?:लो|लेना))"
    r"|नोट\s+कर\s+(?:लो|लेना|ले)"
)
_KEEP = rf"(?:{_ROMAN_KEEP}|{_DEVANAGARI_KEEP})"

# What the verb is about when it comes first: "isko yaad rakhna".
_KEEP_OBJECT = r"(?:isko|ise|ye|yeh|ये|यह|इसको|इसे)"

# What may sit between a request and the fact it is about (the danda is Hindi's full stop).
_SEPARATORS = r"\s:,;.!\-।"

# The request to keep something at the start of a message, as it can be worded. The first form that fits wins, so
# the Hindi form comes first: "remember kar lo" must not be read as "remember" followed by "kar lo".
# It once knew only "remember [that]", "yaad rakhna [ki]" and "note [that]": "remember this: ...", "yaad rakho ..."
# and "please remember ..." were not seen as requests at all, and a bare "remember this." left the stray word
# "this." behind as the fact.
_CUE_FORMS = (
    rf"(?:{_KEEP_OBJECT}\s+)?{_KEEP}(?:\s+(?:ki|कि))?",
    r"(?:remember|memori[sz]e)(?:\s+(?:that|this|these))?",
    r"note\s+(?:down\s+)?(?:that|this)",
    r"note\s+down",
)
_CUE_RE = re.compile(
    r"^\s*" + _LEAD_IN + r"(?:" + "|".join(_CUE_FORMS) + r")(?![\w'])[" + _SEPARATORS + r"]*",
    re.IGNORECASE,
)

# The same request at the END of what was said: "mera naam Abhishek hai, yaad rakhna". The Hindi forms are
# imperative enough to count after a space; the English ones ("..., remember this") only after a comma or a full
# stop, so "I can't remember it" is not a request.
_SUFFIX_CUE_RE = re.compile(
    r"(?:"
    rf"[{_SEPARATORS}]+(?:{_KEEP_OBJECT}\s+)?{_KEEP}"
    r"|[,;:.!\-।]\s*(?:please\s+)?(?:remember\s+(?:this|that|it)|note\s+(?:this|that|down))"
    r")[\s.!।]*$",
    re.IGNORECASE,
)

# What an "I prefer X" / "mujhe X ..." statement can name. The pattern used to take any word after
# "mujhe" or "i prefer", so "mujhe notepad kholna hai" or "I prefer tea" was stored as the user's
# language (and replaced the real one). Only a language counts now.
_LANGUAGES = (
    "hinglish|hindi|english|urdu|punjabi|marathi|gujarati|bengali|bangla|tamil|telugu|kannada|"
    "malayalam|odia|oriya|assamese|nepali|sanskrit|french|german|spanish|portuguese|italian|"
    "russian|japanese|korean|chinese|mandarin|arabic"
)

_BROWSER_WORD = r"(?:primary|favou?rite|default|preferred)"

# Words the browser pattern can catch after "browser" by mistake: "mera primary browser kya hai" asks
# which browser it is, it does not name one, and "primary browser mein ..." is not "Mein".
_NOT_A_BROWSER = frozenset(
    {
        "kya",
        "kaun",
        "kaunsa",
        "kaunsi",
        "konsa",
        "konsi",
        "what",
        "which",
        "is",
        "hai",
        "the",
        "a",
        "an",
        "mein",
        "me",
        "par",
        "pe",
        "ka",
        "ki",
        "ke",
        "se",
        "ko",
        "ho",
        "tha",
        "hota",
        "hoga",
    }
)

# The lookahead at the end is not \b: a Devanagari word ends in a vowel sign that is not \w, so \b finds no edge
# there, and "कबीर" would be read as the question word "कब" followed by something else.
_QUESTION_START_RE = re.compile(
    r"^(?:what|which|who|when|where|why|how|(?:do|did|can|could|would|will|are)\s+you|"
    r"kya|kaun|kaunsa|kaunsi|konsa|konsi|kab|kahan|kyun|kyon|kaise|kitna|kitni|kitne|"
    r"क्या|कौन|कौनसा|कौनसी|कब|कहाँ|कहां|क्यों|कैसे|कितना|कितनी|कितने)(?=[\s?,.!।']|$)",
    re.IGNORECASE,
)


def _is_question(text: str) -> bool:
    """Whether the text asks something rather than tells MJ something to keep."""
    return text.rstrip().endswith("?") or bool(_QUESTION_START_RE.match(text))


# The engine already knows the imperative verbs of both languages - EN_COMMAND_VERBS and
# HI_COMMAND_MARKERS in mj.nlp.constants - because it has to tell a request from a statement to route
# a message to the agent. Memory asks the same question for the same reason, so it asks that classifier
# rather than keeping a second, drifting list of its own.
_CLASSIFIER = UtteranceClassifier()
_LANGUAGE_DETECTOR = LanguageDetector()


def _is_instruction(text: str) -> bool:
    """Whether the text is something the user asked MJ to do, rather than a fact about them.

    "play kro", "open the notepad" and "run the tests" are imperatives: they say what the user wants
    done this once and are meaningless after the turn is over. They are not wrong, so nothing else
    rejects them - but a memory store is for things that stay true, and an instruction stored there is
    replayed back to the model on every later turn as something the user told MJ about themselves.
    """
    language, _confidence = _LANGUAGE_DETECTOR.detect(text)
    return _CLASSIFIER.classify(text, language).is_command


def _normalize(text: str) -> str:
    """Lower-cased text without punctuation, for telling whether two statements are the same one.

    Marks are kept: the vowel signs of Devanagari are not \\w, and stripping them would turn "मेरा" into "मर".
    """
    kept = "".join(
        ch
        for ch in text.lower()
        if ch.isalnum() or ch.isspace() or ch == "_" or unicodedata.category(ch).startswith("M")
    )
    return kept.strip()


def _content_after_cues(text: str) -> tuple[str, bool]:
    """What the user wants kept, and whether they asked for it to be kept.

    The request can come first ("remember that X", "yaad rakho ki X") or last ("X, yaad rakhna"). A request at
    the end only counts with enough before it to be a fact: "kal yaad rakhna" is not one.
    """
    cue = _CUE_RE.match(text)
    if cue:
        return text[cue.end() :].strip(), True
    suffix = _SUFFIX_CUE_RE.search(text)
    if suffix:
        content = text[: suffix.start()].strip()
        if len(content) >= 8 and len(content.split()) >= 3:
            return content, True
    return text, False


def previous_user_message(history: Sequence[Any]) -> str | None:
    """The user's message before the latest one in a conversation window, if there is one.

    The window ends with the message just received, so a "remember this" that says nothing else is asking to keep
    the user's message before it.
    """
    for message in reversed(list(history)[:-1]):
        if getattr(message, "role", None) != "user":
            continue
        content = getattr(message, "content", None)
        if isinstance(content, str) and content.strip():
            return content
    return None


class MemoryExtractor:
    """Extracts typed MemoryCandidate proposals from user utterances.

    Two things count: an explicit request to keep something ("remember that ...", "remember this: ...", "yaad rakho
    ki ...", "please remember ...", or the request last: "mera naam Abhishek hai, yaad rakhna"), whose text is kept as
    it was said minus the request itself; and a few plain statements that name a durable fact (the primary browser,
    the language the user prefers, the current project, a project's backend). A request with nothing else in it
    ("remember this", "yaad rakhna") keeps what the user said just before it when the caller passes that as
    `previous_text`, and nothing otherwise. A question is neither, and neither is a request for something
    to be done ("play kro", "open the notepad") - however the user came to ask about it.
    """

    # Specific preference and fact patterns
    _BROWSER_PREF_RE = re.compile(
        rf"(?:(?:mera\s+|my\s+)?{_BROWSER_WORD}\s+browser\s+(?:is\s+|hai\s+)?(\w+)"
        rf"|(?:ab\s+)?(\w+)\s+(?:mera\s+)?{_BROWSER_WORD}\s+browser\s+(?:is\s+|hai))",
        re.IGNORECASE,
    )

    _LANGUAGE_PREF_RE = re.compile(
        rf"\b(?:i\s+prefer|mujhe)\s+({_LANGUAGES})\b"
        r"(?:\s+mein\s+baat\s+karna\s+pasand\s+hai|\s+language|\s+preference)?",
        re.IGNORECASE,
    )

    _PROJECT_CONTEXT_RE = re.compile(
        r"(?:main\s+([\w-]+)\s+project\s+par\s+kaam\s+kar\s+raha\s+hoon|([\w-]+)\s+is\s+my\s+current\s+project)",
        re.IGNORECASE,
    )

    _TECH_STACK_RE = re.compile(
        r"(?:([\w-]+)\s+ka\s+main\s+backend\s+([\w-]+)\s+mein\s+hai|([\w-]+)\s+backend\s+is\s+in\s+([\w-]+))",
        re.IGNORECASE,
    )

    def extract_candidate(
        self,
        text: str,
        source: MemorySource = MemorySource.USER_EXPLICIT,
        previous_text: str | None = None,
    ) -> MemoryCandidate | None:
        """Analyze text to create a MemoryCandidate if explicit memory cue or key pattern exists."""
        clean = unicodedata.normalize("NFC", text).strip()

        content, requested = _content_after_cues(clean)
        if requested and not content:
            return self._candidate_from_previous(previous_text, source)
        return self._candidate_from(content, explicit=requested, source=source, raw_prompt=clean)

    def _candidate_from_previous(self, previous_text: str | None, source: MemorySource) -> MemoryCandidate | None:
        """A request with nothing else in it asks to keep what the user said just before.

        The request being made now is what licenses this: the user pointed at that message, so
        `explicit` is true of the text they pointed at. It says nothing about whether that text is
        something worth keeping forever - a user who says "play kro" and then "yaad rakhna" has asked
        for a request to be remembered, not for a standing fact about themselves. So this does not
        treat the request as proof; it hands the text to `_candidate_from`, which still has to find a
        fact in it, and drops the imperatives.
        """
        if not previous_text:
            return None
        earlier = unicodedata.normalize("NFC", previous_text).strip()
        # `requested` here belongs to the message BEFORE, and only says that that message was itself a
        # request ("remember that X", "X, yaad rakhna"). Whether it was asked for or not, the request
        # that matters is the one being made now, so it is what `explicit` records; taking this one
        # instead would mean "yaad rakhna" after any unrequested statement stored nothing at all.
        content, _previously_requested = _content_after_cues(earlier)
        if not content:
            return None
        return self._candidate_from(content, explicit=True, source=source, raw_prompt=earlier)

    def _candidate_from(
        self,
        content: str,
        *,
        explicit: bool,
        source: MemorySource,
        raw_prompt: str,
    ) -> MemoryCandidate | None:
        """The memory a piece of text amounts to. `explicit` is whether the user asked for it to be kept."""
        # A question asks, it does not tell: "mera primary browser kya hai" is not a browser to keep.
        if _is_question(content):
            return None

        # 1. Browser Preference
        match_browser = self._BROWSER_PREF_RE.search(content)
        if match_browser:
            raw_browser = match_browser.group(1) or match_browser.group(2)
            if raw_browser.lower() not in _NOT_A_BROWSER:
                browser_name = raw_browser.title()
                return MemoryCandidate(
                    category=MemoryCategory.PREFERENCE,
                    content=f"Primary browser is {browser_name}.",
                    normalized_content=f"primary browser {browser_name.lower()}",
                    subject_key="preferred_browser",
                    importance=0.90,
                    source=source,
                    confidence=0.95,
                    metadata={"browser": browser_name, "raw_prompt": raw_prompt},
                )

        # 2. Language Preference
        match_lang = self._LANGUAGE_PREF_RE.search(content)
        if match_lang:
            lang_name = match_lang.group(1).title()
            return MemoryCandidate(
                category=MemoryCategory.PREFERENCE,
                content=f"User prefers {lang_name}.",
                normalized_content=f"preferred language {lang_name.lower()}",
                subject_key="preferred_language",
                importance=0.90,
                source=source,
                confidence=0.95,
                metadata={"language": lang_name, "raw_prompt": raw_prompt},
            )

        # 3. Project Context
        match_proj = self._PROJECT_CONTEXT_RE.search(content)
        if match_proj:
            proj_name = (match_proj.group(1) or match_proj.group(2)).upper()
            return MemoryCandidate(
                category=MemoryCategory.PROJECT_CONTEXT,
                content=f"Current project is {proj_name}.",
                normalized_content=f"current project {proj_name.lower()}",
                subject_key="current_project",
                importance=0.85,
                source=source,
                confidence=0.95,
                metadata={"project": proj_name, "raw_prompt": raw_prompt},
            )

        # 4. Tech Stack / Project Architecture
        match_tech = self._TECH_STACK_RE.search(content)
        if match_tech:
            proj = (match_tech.group(1) or match_tech.group(3)).upper()
            tech = (match_tech.group(2) or match_tech.group(4)).title()
            return MemoryCandidate(
                category=MemoryCategory.PROJECT_CONTEXT,
                content=f"{proj} backend is built with {tech}.",
                normalized_content=f"{proj.lower()} backend {tech.lower()}",
                subject_key=f"{proj.lower()}_backend",
                importance=0.80,
                source=source,
                confidence=0.95,
                metadata={"project": proj, "tech": tech, "raw_prompt": raw_prompt},
            )

        # 5. General Explicit Remember Command ("Remember that my dog's name is Bruno")
        #
        # This is the only pattern that takes whatever text it is given, so it is also the only one
        # that has to be able to tell a fact from something the user asked MJ to do. The four above
        # are exempt because they name their own subject ("my primary browser is ...", "AIQA ka main
        # backend ...") and so cannot match an instruction - and because the router's imperative
        # vocabulary reads "kar" in "AIQA project par kaam kar raha hoon" as a command, which would
        # otherwise throw away a real project fact.
        if explicit and len(content) >= 5 and not _is_instruction(content):
            norm = _normalize(content)
            if not norm:
                return None
            return MemoryCandidate(
                category=MemoryCategory.FACT,
                content=content,
                normalized_content=norm,
                subject_key=None,
                importance=0.75,
                source=source,
                confidence=0.90,
                metadata={"raw_prompt": raw_prompt},
            )

        return None
