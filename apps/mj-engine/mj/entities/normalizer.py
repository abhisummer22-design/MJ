"""Normalization module for extracted entity values."""

import re
from typing import ClassVar


class EntityNormalizer:
    """Canonical value normalizer for applications, websites, paths, and percentages."""

    APP_MAP: ClassVar[dict[str, str]] = {
        "chrome": "Chrome",
        "google chrome": "Chrome",
        "notepad": "Notepad",
        "edge": "Edge",
        "msedge": "Edge",
        "microsoft edge": "Edge",
        "task manager": "Task Manager",
        "taskmgr": "Task Manager",
        "calculator": "Calculator",
        "calc": "Calculator",
        "terminal": "Terminal",
        "powershell": "PowerShell",
        "cmd": "Command Prompt",
        "command prompt": "Command Prompt",
        "vscode": "VSCode",
        "visual studio code": "VSCode",
        "word": "Word",
        "winword": "Word",
        "excel": "Excel",
        "spotify": "Spotify",
    }

    WEBSITE_MAP: ClassVar[dict[str, str]] = {
        "youtube": "YouTube",
        "youtube.com": "YouTube",
        "www.youtube.com": "YouTube",
        "google": "Google",
        "google.com": "Google",
        "www.google.com": "Google",
        "github": "GitHub",
        "github.com": "GitHub",
        "reddit": "Reddit",
        "reddit.com": "Reddit",
        "wikipedia": "Wikipedia",
        "wikipedia.org": "Wikipedia",
        "twitter": "Twitter",
        "x.com": "Twitter",
    }

    FOLDER_MAP: ClassVar[dict[str, str]] = {
        "downloads": "Downloads",
        "documents": "Documents",
        "desktop": "Desktop",
        "pictures": "Pictures",
        "videos": "Videos",
        "music": "Music",
    }

    def normalize_application(self, raw_app: str) -> str:
        """Standardize application name to title case canonical form."""
        key = raw_app.lower().strip()
        return self.APP_MAP.get(key, raw_app.strip().title())

    def normalize_website(self, raw_site: str) -> str:
        """Standardize website name or domain to canonical name."""
        key = raw_site.lower().strip()
        return self.WEBSITE_MAP.get(key, raw_site.strip())

    def normalize_folder_or_path(self, raw_path: str) -> str:
        """Standardize standard user directory names."""
        key = raw_path.lower().strip()
        return self.FOLDER_MAP.get(key, raw_path.strip())

    def normalize_percentage(self, raw_pct: str) -> tuple[int, str]:
        """Extract integer percentage value and canonical string representation."""
        match = re.search(r"(\d+)", raw_pct)
        if match:
            val = int(match.group(1))
            return val, f"{val}%"
        return 0, raw_pct.strip()
