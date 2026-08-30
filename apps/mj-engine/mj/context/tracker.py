"""Dialogue turn tracking, subject extraction, and user correction handling."""

import re
from typing import ClassVar

from mj.context.models import ConversationContext
from mj.context.policy import CORRECTION_MARKERS


class TurnTracker:
    """Tracks state evolutions across dialogue turns and handles explicit subject updates and corrections."""

    # Common known applications
    KNOWN_APPS: ClassVar[dict[str, str]] = {
        "chrome": "Chrome",
        "notepad": "Notepad",
        "edge": "Edge",
        "calculator": "Calculator",
        "spotify": "Spotify",
        "terminal": "Terminal",
        "powershell": "PowerShell",
        "vscode": "VSCode",
        "word": "Word",
        "excel": "Excel",
    }

    # Common known websites
    KNOWN_WEBSITES: ClassVar[dict[str, str]] = {
        "youtube": "YouTube",
        "google": "Google",
        "github": "GitHub",
        "reddit": "Reddit",
        "wikipedia": "Wikipedia",
        "twitter": "Twitter",
    }

    _SEARCH_KW_RE: ClassVar[re.Pattern[str]] = re.compile(r"\b(?:search|dhoondo|khojo)\b", re.IGNORECASE)
    _COMMAND_WORDS_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"\b(?:karo|kardo|karna|please|for|songs|video|videos)\b", re.IGNORECASE
    )

    def update_context_from_input(
        self,
        text: str,
        context: ConversationContext,
    ) -> None:
        """Analyze user text to update active subjects, active applications, or apply user corrections."""
        lower = text.lower().strip()

        # 1. Check for User Correction ("Nahi, Edge kholo", "No, open Notepad instead")
        is_correction = any(re.search(r"\b" + re.escape(marker) + r"\b", lower) for marker in CORRECTION_MARKERS)

        # 2. Extract Application Mentions
        found_app: str | None = None
        for app_key, app_name in self.KNOWN_APPS.items():
            if re.search(r"\b" + re.escape(app_key) + r"\b", lower):
                found_app = app_name
                break

        # 3. Extract Website Mentions
        found_site: str | None = None
        for site_key, site_name in self.KNOWN_WEBSITES.items():
            if re.search(r"\b" + re.escape(site_key) + r"\b", lower):
                found_site = site_name
                break

        # 4. Extract Search Queries ("Arijit Singh search karo", "search Python 3.12")
        if self._SEARCH_KW_RE.search(lower):
            cleaned = self._SEARCH_KW_RE.sub("", lower)
            cleaned = self._COMMAND_WORDS_RE.sub("", cleaned).strip()
            cleaned = re.sub(r"[^\w\s]", "", cleaned).strip()
            if cleaned:
                context.active_object = cleaned.title()
                if context.active_object not in context.active_candidates:
                    context.active_candidates.append(context.active_object)

        # 5. Apply Updates or Corrections
        if found_app:
            context.active_application = found_app
            context.active_subject = found_app
            if is_correction:
                # Replace candidates with corrected app
                context.active_candidates = [found_app]
            elif found_app not in context.active_candidates:
                context.active_candidates.append(found_app)

        if found_site:
            context.active_website = found_site
            context.active_subject = found_site
            if found_site not in context.active_candidates:
                context.active_candidates.append(found_site)

        # 6. Extract Folder Mentions ("Downloads folder kholo")
        folder_match = re.search(r"(\w+)\s+(?:folder|directory)", lower)
        if folder_match:
            folder_name = folder_match.group(1).title()
            context.active_object = folder_name
            context.active_subject = folder_name
            if folder_name not in context.active_candidates:
                context.active_candidates.append(folder_name)
