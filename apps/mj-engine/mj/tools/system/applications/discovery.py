"""Application discovery service scanning and cataloging trusted Windows applications."""

import os
import shutil
import time
from pathlib import Path
from typing import Any, Final

from mj.core.logging import get_logger
from mj.tools.system.applications.models import ApplicationRecord

logger = get_logger("mj.tools.system.applications.discovery")

# Standard Windows Built-In Core Utilities
KNOWN_CORE_WINDOWS_APPS: Final[list[dict[str, Any]]] = [
    {
        "id": "app-notepad",
        "name": "Notepad",
        "executable": "notepad.exe",
        "aliases": ["notepad", "text editor", "textedit", "note pad"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-calculator",
        "name": "Calculator",
        "executable": "calc.exe",
        "aliases": ["calc", "calculator", "hisab"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-paint",
        "name": "Paint",
        "executable": "mspaint.exe",
        "aliases": ["paint", "mspaint", "draw"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-explorer",
        "name": "File Explorer",
        "executable": "explorer.exe",
        "aliases": ["explorer", "file explorer", "my computer", "files"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-cmd",
        "name": "Command Prompt",
        "executable": "cmd.exe",
        "aliases": ["cmd", "command prompt", "terminal"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-powershell",
        "name": "Windows PowerShell",
        "executable": "powershell.exe",
        "aliases": ["powershell", "ps", "posh"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-terminal",
        "name": "Windows Terminal",
        "executable": "wt.exe",
        "aliases": ["wt", "windows terminal"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-chrome",
        "name": "Google Chrome",
        "executable": "chrome.exe",
        "aliases": ["chrome", "google chrome", "browser"],
        "publisher": "Google LLC",
    },
    {
        "id": "app-edge",
        "name": "Microsoft Edge",
        "executable": "msedge.exe",
        "aliases": ["edge", "msedge", "microsoft edge"],
        "publisher": "Microsoft Corporation",
    },
    {
        "id": "app-firefox",
        "name": "Mozilla Firefox",
        "executable": "firefox.exe",
        "aliases": ["firefox", "mozilla", "mozilla firefox"],
        "publisher": "Mozilla Corporation",
    },
    {
        "id": "app-vscode",
        "name": "Visual Studio Code",
        "executable": "code.exe",
        "aliases": ["vscode", "vs code", "visual studio code", "code"],
        "publisher": "Microsoft Corporation",
    },
]


class ApplicationDiscoveryService:
    """Discovers, indexes, and caches trusted executable applications on the host system."""

    def __init__(self, cache_ttl_seconds: float = 300.0) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cached_catalog: list[ApplicationRecord] | None = None
        self._last_scan_time: float = 0.0

    def discover_applications(self, force_refresh: bool = False) -> list[ApplicationRecord]:
        """Scan system and return catalog of available application records."""
        now = time.time()
        if (
            self._cached_catalog is not None
            and not force_refresh
            and (now - self._last_scan_time) < self.cache_ttl_seconds
        ):
            return list(self._cached_catalog)

        catalog: list[ApplicationRecord] = []
        seen_paths: set[str] = set()

        # 1. Discover Built-In & Known Applications
        for item in KNOWN_CORE_WINDOWS_APPS:
            exe_name = item["executable"]
            resolved_path = self._resolve_executable_path(exe_name)
            if resolved_path and resolved_path.lower() not in seen_paths:
                seen_paths.add(resolved_path.lower())
                catalog.append(
                    ApplicationRecord(
                        application_id=item["id"],
                        display_name=item["name"],
                        executable_name=exe_name,
                        executable_path=resolved_path,
                        source="known_app",
                        publisher=item.get("publisher"),
                        confidence=1.0,
                        aliases=item.get("aliases", []),
                    )
                )

        # 2. Discover Standard Program Files & AppData Executables
        self._scan_standard_directories(catalog, seen_paths)

        self._cached_catalog = catalog
        self._last_scan_time = now
        logger.info("Application discovery completed: %d applications cataloged", len(catalog))
        return list(catalog)

    def _resolve_executable_path(self, executable_name: str) -> str | None:
        """Find the full path of an executable via PATH or standard Windows directories."""
        # Check shutil.which
        found = shutil.which(executable_name)
        if found:
            return str(Path(found).resolve())

        # Check standard Windows directories
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidates = [
            Path(sys_root) / "System32" / executable_name,
            Path(sys_root) / executable_name,
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / executable_name,
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / executable_name,
            Path(os.environ.get("LocalAppData", "")) / "Programs" / executable_name,
        ]

        for p in candidates:
            if p.exists() and p.is_file():
                return str(p.resolve())

        return None

    def _scan_standard_directories(self, catalog: list[ApplicationRecord], seen_paths: set[str]) -> None:
        """Probe standard locations for popular productivity apps."""
        known_locations = [
            (
                "app-chrome",
                "Google Chrome",
                "chrome.exe",
                [
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                ],
                ["chrome", "google chrome"],
                "Google LLC",
            ),
            (
                "app-edge",
                "Microsoft Edge",
                "msedge.exe",
                [
                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                ],
                ["edge", "msedge"],
                "Microsoft Corporation",
            ),
            (
                "app-vscode",
                "Visual Studio Code",
                "code.exe",
                [
                    os.path.expandvars(r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"),
                    r"C:\Program Files\Microsoft VS Code\Code.exe",
                ],
                ["vscode", "vs code", "code"],
                "Microsoft Corporation",
            ),
        ]

        for app_id, name, exe, paths, aliases, publisher in known_locations:
            for path_str in paths:
                p = Path(path_str)
                if p.exists() and p.is_file() and str(p).lower() not in seen_paths:
                    seen_paths.add(str(p).lower())
                    catalog.append(
                        ApplicationRecord(
                            application_id=app_id,
                            display_name=name,
                            executable_name=exe,
                            executable_path=str(p.resolve()),
                            source="standard_install",
                            publisher=publisher,
                            confidence=0.95,
                            aliases=aliases,
                        )
                    )
                    break

    def get_by_id(self, application_id: str) -> ApplicationRecord | None:
        """Retrieve application by exact application_id."""
        catalog = self.discover_applications()
        for rec in catalog:
            if rec.application_id.lower() == application_id.lower():
                return rec
        return None
