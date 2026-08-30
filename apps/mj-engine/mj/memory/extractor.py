"""Rule-based extractor for identifying explicit user memory statements."""

import re

from mj.domain.enums import MemoryCategory
from mj.memory.models import MemoryCandidate, MemorySource


class MemoryExtractor:
    """Extracts typed MemoryCandidate proposals from user utterances."""

    _REMEMBER_PREFIX_RE = re.compile(
        r"^(?:remember\s+(?:that\s+)?|yaad\s+rakhna\s+(?:ki\s+)?|note\s+(?:that\s+)?)",
        re.IGNORECASE,
    )

    # Specific preference and fact patterns
    _BROWSER_PREF_RE = re.compile(
        r"(?:(?:mera\s+|my\s+)?primary\s+browser\s+(?:is\s+|hai\s+)?(\w+)|(?:ab\s+)?(\w+)\s+(?:mera\s+)?primary\s+browser\s+(?:is\s+|hai))",
        re.IGNORECASE,
    )

    _LANGUAGE_PREF_RE = re.compile(
        r"(?:(?:i\s+prefer\s+|mujhe\s+)(\w+)(?:\s+mein\s+baat\s+karna\s+pasand\s+hai|\s+language|\s+preference)?)",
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

        is_explicit_prefix = bool(self._REMEMBER_PREFIX_RE.search(clean))
        stripped_content = self._REMEMBER_PREFIX_RE.sub("", clean).strip()

        # 1. Browser Preference
        match_browser = self._BROWSER_PREF_RE.search(stripped_content)
        if match_browser:
            browser_name = (match_browser.group(1) or match_browser.group(2)).title()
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
