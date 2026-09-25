"""Rule-based extractor for identifying explicit user memory statements."""

import re

from mj.domain.enums import MemoryCategory
from mj.memory.models import MemoryCandidate, MemorySource

# Words people put in front of the request itself: "please remember ...", "MJ, yaad rakho ...",
# "can you remember ...".
_LEAD_IN = (
    r"(?:(?:(?:please|pls|plz|hey|hi|hello|ok|okay|mj|ji|aur|toh)[\s,]+)"
    r"|(?:(?:can|could|will|would)\s+you\s+(?:please\s+)?))*"
)

# The request to keep something, as it can be worded. The first form that fits wins, so the more
# specific ones come first ("note kar lo" must not be read as "note" followed by "kar lo").
_CUE_FORMS = (
    r"(?:remember|memori[sz]e)(?:\s+(?:that|this|these))?",
    r"note\s+kar\s+(?:lo|lena|le)(?:\s+ki)?",
    r"note\s+(?:down\s+)?(?:that|this)",
    r"note\s+down",
    (
        r"(?:(?:ye|yeh|isko|ise)\s+)?yaad\s+"
        r"(?:rakh(?:na|no|o|iye|ie|ein|en|e)|rakh\s*(?:lo|lena|le)|kar\s+(?:lo|lena))(?:\s+ki)?"
    ),
)

# The request at the very start of the message, plus whatever separates it from the fact. It once knew
# only "remember [that]", "yaad rakhna [ki]" and "note [that]": "remember this: ...", "yaad rakho ..." and
# "please remember ..." were not seen as requests at all, and a bare "remember this." left the stray
# word "this." behind as the fact.
_CUE_RE = re.compile(
    r"^\s*" + _LEAD_IN + r"(?:" + "|".join(_CUE_FORMS) + r")(?![\w'])[\s:,;.!\-]*",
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

_QUESTION_START_RE = re.compile(
    r"^(?:what|which|who|when|where|why|how|"
    r"kya|kaun|kaunsa|kaunsi|konsa|konsi|kab|kahan|kyun|kyon|kaise|kitna|kitni|kitne)\b",
    re.IGNORECASE,
)


def _is_question(text: str) -> bool:
    """Whether the text asks something rather than tells MJ something to keep."""
    return text.rstrip().endswith("?") or bool(_QUESTION_START_RE.match(text))


class MemoryExtractor:
    """Extracts typed MemoryCandidate proposals from user utterances.

    Two things count: an explicit request to keep something ("remember that ...", "remember this: ...",
    "yaad rakho ki ...", "please remember ..."), whose text is kept as it was said minus the request
    itself; and a few plain statements that name a durable fact (the primary browser, the language the
    user prefers, the current project, a project's backend). A question is neither, and a request with
    nothing after it ("remember this") keeps nothing.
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
    ) -> MemoryCandidate | None:
        """Analyze text to create a MemoryCandidate if explicit memory cue or key pattern exists."""
        clean = text.strip()

        cue = _CUE_RE.match(clean)
        is_explicit_prefix = cue is not None
        stripped_content = clean[cue.end() :].strip() if cue else clean

        # A question asks, it does not tell: "mera primary browser kya hai" is not a browser to keep.
        if _is_question(stripped_content):
            return None

        # 1. Browser Preference
        match_browser = self._BROWSER_PREF_RE.search(stripped_content)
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
                    metadata={"browser": browser_name, "raw_prompt": clean},
                )

        # 2. Language Preference
        match_lang = self._LANGUAGE_PREF_RE.search(stripped_content)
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
                metadata={"language": lang_name, "raw_prompt": clean},
            )

        # 3. Project Context
        match_proj = self._PROJECT_CONTEXT_RE.search(stripped_content)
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
                metadata={"project": proj_name, "raw_prompt": clean},
            )

        # 4. Tech Stack / Project Architecture
        match_tech = self._TECH_STACK_RE.search(stripped_content)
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
                metadata={"project": proj, "tech": tech, "raw_prompt": clean},
            )

        # 5. General Explicit Remember Command ("Remember that my dog's name is Bruno")
        if is_explicit_prefix and len(stripped_content) >= 5:
            norm = re.sub(r"[^\w\s]", "", stripped_content.lower()).strip()
            if not norm:
                return None
            return MemoryCandidate(
                category=MemoryCategory.FACT,
                content=stripped_content,
                normalized_content=norm,
                subject_key=None,
                importance=0.75,
                source=source,
                confidence=0.90,
                metadata={"raw_prompt": clean},
            )

        return None
