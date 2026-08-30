"""Safety and integrity validator for resolved LocationRecords."""

import os
from pathlib import Path
from typing import ClassVar

from mj.tools.system.locations.errors import (
    DriveNotFoundError,
    InvalidLocationError,
    LocationNotFoundError,
)
from mj.tools.system.locations.models import LocationRecord, TargetType


class LocationTargetValidator:
    """Performs safety checks and filesystem validation on resolved LocationRecords before launch."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}
    PROHIBITED_EXTENSIONS: ClassVar[set[str]] = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".vbs", ".com", ".scr"}

    def validate(self, record: LocationRecord) -> str:
        """Validate target location record and return the sanitized string for the Windows adapter.

        Raises:
            InvalidLocationError: If forbidden characters or prohibited file types are found.
            DriveNotFoundError: If target drive does not exist.
            LocationNotFoundError: If directory does not exist on disk.
        """
        # Check all string fields for command injection tokens
        fields_to_check = [
            record.name,
            record.raw_input,
            record.normalized_target,
            record.resolved_path,
            record.display_name,
        ]
        for val in fields_to_check:
            if any(c in val for c in self.FORBIDDEN_CHARS):
                raise InvalidLocationError(val, "Contains forbidden shell characters or redirection operators.")

        # 1. Virtual targets (This PC, File Explorer root)
        if record.is_virtual:
            if record.target_type == TargetType.THIS_PC:
                if not (record.resolved_path.startswith("shell:::{") or record.resolved_path.startswith("::{")):
                    raise InvalidLocationError(record.resolved_path, "Malformed virtual CLSID for This PC.")
                return record.resolved_path
            elif record.target_type == TargetType.FILE_EXPLORER:
                return ""

        # 2. Drive target validation
        if record.target_type == TargetType.DRIVE:
            drive_clean = record.resolved_path.rstrip("\\/") + "\\"
            if os.name == "nt" and not os.path.exists(drive_clean):
                raise DriveNotFoundError(record.name)
            return drive_clean

        # 3. Known Folder or Path directory validation
        target_path = Path(record.resolved_path)

        # Prohibit executable binaries
        if target_path.suffix.lower() in self.PROHIBITED_EXTENSIONS:
            raise InvalidLocationError(
                str(target_path),
                "Executable files cannot be launched via file location navigator.",
            )

        if not target_path.exists():
            raise LocationNotFoundError(record.name, f"Resolved path '{target_path}' does not exist on disk.")

        return str(target_path.resolve())
