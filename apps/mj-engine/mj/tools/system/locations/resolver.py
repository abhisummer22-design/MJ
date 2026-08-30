"""Location and File Explorer Target Resolver."""

import os
import re
import tempfile
from pathlib import Path
from typing import ClassVar

from mj.tools.system.locations.errors import (
    InvalidLocationError,
)
from mj.tools.system.locations.models import (
    LocationCandidate,
    LocationRecord,
    LocationResolutionResult,
    TargetType,
)


class LocationResolver:
    """Normalizes and resolves queries into validated LocationRecord structures."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    THIS_PC_ALIASES: ClassVar[set[str]] = {
        "this pc",
        "this_pc",
        "thispc",
        "this-pc",
        "my computer",
        "my_computer",
        "mycomputer",
        "computer",
        "pc",
    }

    FILE_EXPLORER_ALIASES: ClassVar[set[str]] = {
        "file explorer",
        "file_explorer",
        "fileexplorer",
        "file-explorer",
        "explorer",
        "windows explorer",
        "windows_explorer",
    }

    KNOWN_FOLDER_MAP: ClassVar[dict[str, str]] = {
        "downloads": "Downloads",
        "download": "Downloads",
        "documents": "Documents",
        "document": "Documents",
        "my documents": "Documents",
        "my_documents": "Documents",
        "docs": "Documents",
        "desktop": "Desktop",
        "pictures": "Pictures",
        "picture": "Pictures",
        "photos": "Pictures",
        "photo": "Pictures",
        "my pictures": "Pictures",
        "music": "Music",
        "songs": "Music",
        "my music": "Music",
        "videos": "Videos",
        "video": "Videos",
        "movies": "Videos",
        "my videos": "Videos",
        "home": "Home",
        "user": "Home",
        "userprofile": "Home",
        "user profile": "Home",
        "temp": "Temp",
        "temporary": "Temp",
    }

    DRIVE_REGEX: ClassVar[re.Pattern[str]] = re.compile(
        r"^(?:drive\s+)?([a-zA-Z])(?::|(?:\s+drive)|(?::[\\/]))?$|^([a-zA-Z]):[\\/]?$",
        re.IGNORECASE,
    )

    def _clean_input(self, raw_input: str) -> str:
        """Strip surrounding quotes, whitespace, and conversational Hindi/English action verbs."""
        text = raw_input.strip().strip("'\"`")

        # Strip conversational trailing phrases
        trailing_noise = [
            r"\b(?:kholo|khol\s+do|open\s+karo|open\s+kardo|open|karo|bana\s+do)\b",
            r"\b(?:folder\s+kholo|folder|directory)\b",
            # English request wrappers ("show me desktop", "can you open downloads please")
            r"^\s*(?:show\s+me|show|give\s+me|take\s+me\s+to|go\s+to|can\s+you|could\s+you|please)\b",
            r"\bplease\b",
        ]
        cleaned = text
        for pat in trailing_noise:
            cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

        return cleaned if cleaned else text

    def _resolve_known_folder_path(self, folder_key: str) -> Path:
        """Determine actual filesystem directory for standard known folder."""
        home = Path.home()
        if folder_key == "downloads":
            return home / "Downloads"
        elif folder_key in {"documents", "document", "my documents", "my_documents", "docs"}:
            return home / "Documents"
        elif folder_key == "desktop":
            return home / "Desktop"
        elif folder_key in {"pictures", "picture", "photos", "photo", "my pictures"}:
            return home / "Pictures"
        elif folder_key in {"music", "songs", "my music"}:
            return home / "Music"
        elif folder_key in {"videos", "video", "movies", "my videos"}:
            return home / "Videos"
        elif folder_key in {"home", "user", "userprofile", "user profile"}:
            return home
        elif folder_key in {"temp", "temporary"}:
            return Path(tempfile.gettempdir())
        return home / folder_key.title()

    def resolve(self, query: str) -> LocationResolutionResult:
        """Resolve a raw target query into a LocationResolutionResult.

        Raises:
            InvalidLocationError: If query contains forbidden characters.
        """
        if not query or not query.strip():
            raise InvalidLocationError("", "Query cannot be empty.")

        raw_trimmed = query.strip().strip("'\"`")

        # 1. Security Check: Reject command injection characters immediately
        if any(c in raw_trimmed for c in self.FORBIDDEN_CHARS):
            raise InvalidLocationError(
                raw_trimmed,
                "Query contains forbidden command separator or redirection characters.",
            )

        cleaned = self._clean_input(raw_trimmed)
        norm_key = cleaned.lower().strip()

        # 2. Check for This PC / My Computer
        if norm_key in self.THIS_PC_ALIASES or norm_key.replace("-", " ") in self.THIS_PC_ALIASES:
            rec = LocationRecord(
                target_type=TargetType.THIS_PC,
                name="This PC",
                raw_input=query,
                normalized_target="this_pc",
                resolved_path="shell:::{20D04FE0-3AEA-1069-A2D8-08002B30309D}",
                display_name="This PC",
                is_virtual=True,
            )
            return LocationResolutionResult(
                resolved=True,
                record=rec,
                candidates=[LocationCandidate(record=rec, score=0.99, match_type="exact_alias")],
            )

        # 3. Check for Root File Explorer
        if norm_key in self.FILE_EXPLORER_ALIASES or norm_key.replace("-", " ") in self.FILE_EXPLORER_ALIASES:
            rec = LocationRecord(
                target_type=TargetType.FILE_EXPLORER,
                name="File Explorer",
                raw_input=query,
                normalized_target="file_explorer",
                resolved_path="",
                display_name="File Explorer",
                is_virtual=True,
            )
            return LocationResolutionResult(
                resolved=True,
                record=rec,
                candidates=[LocationCandidate(record=rec, score=0.99, match_type="exact_alias")],
            )

        # 4. Check for Drive Pattern (e.g. 'C:', 'c', 'C drive', 'D:\', 'drive d')
        drive_match = self.DRIVE_REGEX.match(cleaned) or self.DRIVE_REGEX.match(raw_trimmed)
        if drive_match:
            letter = (drive_match.group(1) or drive_match.group(2)).upper()
            drive_path = f"{letter}:\\"

            # Verify drive existence on host system if on Windows
            if os.name == "nt" and not os.path.exists(drive_path):
                return LocationResolutionResult(
                    resolved=False,
                    error_code="DRIVE_NOT_FOUND",
                    message=f"Drive '{letter}:' does not exist on this Windows host.",
                )

            rec = LocationRecord(
                target_type=TargetType.DRIVE,
                name=f"{letter}:",
                raw_input=query,
                normalized_target=f"{letter.lower()}:",
                resolved_path=drive_path,
                display_name=f"{letter}: Drive",
                is_virtual=False,
            )
            return LocationResolutionResult(
                resolved=True,
                record=rec,
                candidates=[LocationCandidate(record=rec, score=0.98, match_type="drive_pattern")],
            )

        # 5. Check for Standard Known Folders
        if norm_key in self.KNOWN_FOLDER_MAP:
            folder_label = self.KNOWN_FOLDER_MAP[norm_key]
            folder_path = self._resolve_known_folder_path(norm_key)

            if not folder_path.exists():
                return LocationResolutionResult(
                    resolved=False,
                    error_code="KNOWN_FOLDER_UNAVAILABLE",
                    message=f"Known folder '{folder_label}' was not found at '{folder_path}'.",
                )

            rec = LocationRecord(
                target_type=TargetType.KNOWN_FOLDER,
                name=folder_label,
                raw_input=query,
                normalized_target=norm_key,
                resolved_path=str(folder_path.resolve()),
                display_name=folder_label,
                is_virtual=False,
            )
            return LocationResolutionResult(
                resolved=True,
                record=rec,
                candidates=[LocationCandidate(record=rec, score=0.95, match_type="known_folder")],
            )

        # 6. Check for Direct Filesystem Path / Directory
        try:
            expanded = os.path.expanduser(cleaned)
            candidate_path = Path(expanded)

            # Prohibit launching executable files through location navigator
            if candidate_path.suffix.lower() in {".exe", ".bat", ".cmd", ".ps1", ".msi", ".vbs"}:
                return LocationResolutionResult(
                    resolved=False,
                    error_code="INVALID_LOCATION",
                    message="Executable files cannot be opened as system locations. Use system.open_application instead.",
                )

            if candidate_path.exists():
                resolved_dir = candidate_path.resolve()
                rec = LocationRecord(
                    target_type=TargetType.PATH,
                    name=resolved_dir.name or str(resolved_dir),
                    raw_input=query,
                    normalized_target=str(resolved_dir).lower(),
                    resolved_path=str(resolved_dir),
                    display_name=resolved_dir.name or str(resolved_dir),
                    is_virtual=False,
                )
                return LocationResolutionResult(
                    resolved=True,
                    record=rec,
                    candidates=[LocationCandidate(record=rec, score=0.90, match_type="absolute_path")],
                )
        except Exception:  # noqa: BLE001, S110
            pass

        # 7. No match found
        return LocationResolutionResult(
            resolved=False,
            error_code="LOCATION_NOT_FOUND",
            message=f"Location '{query}' does not exist on disk or could not be recognized.",
        )
