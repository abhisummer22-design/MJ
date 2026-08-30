"""Search Scope Resolver converting scope requests into validated directory paths."""

import os
from pathlib import Path
from typing import ClassVar

from mj.tools.system.locations.models import TargetType
from mj.tools.system.locations.resolver import LocationResolver
from mj.tools.system.search.errors import (
    InvalidSearchScopeError,
    SearchScopeAccessDeniedError,
    SearchScopeNotFoundError,
)


class SearchScopeResolver:
    """Resolves search scope strings (known folders, drives, virtual roots, paths) into safe directory paths."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    def __init__(self, location_resolver: LocationResolver | None = None) -> None:
        self.location_resolver = location_resolver or LocationResolver()

    def resolve_scope(self, scope_str: str | None) -> tuple[str, Path]:
        """Resolve a raw scope string to a canonical display name and validated Path.

        Returns:
            Tuple of (scope_label, resolved_path).

        Raises:
            InvalidSearchScopeError: If scope contains forbidden chars or invalid traversal.
            SearchScopeNotFoundError: If resolved directory does not exist.
            SearchScopeAccessDeniedError: If resolved directory is not accessible.
        """
        raw = (scope_str or "Downloads").strip().strip("'\"`")
        if not raw:
            raw = "Downloads"

        if any(c in raw for c in self.FORBIDDEN_CHARS):
            raise InvalidSearchScopeError(raw, "Scope contains forbidden shell or control characters.")

        # Check for This PC / My Computer
        norm = raw.lower().replace("-", " ").replace("_", " ").strip()
        if norm in {"this pc", "my computer", "thispc", "mycomputer", "computer", "pc", "mere pc", "all"}:
            home_path = Path.home().resolve()
            return "This PC (User Profile)", home_path

        # Resolve through LocationResolver
        loc_res = self.location_resolver.resolve(raw)
        if not loc_res.resolved or loc_res.record is None:
            # Fallback: check if direct path exists
            try:
                candidate = Path(os.path.expanduser(raw)).resolve()
                if candidate.exists() and candidate.is_dir():
                    return candidate.name or str(candidate), candidate
            except Exception:  # noqa: BLE001, S110
                pass
            raise SearchScopeNotFoundError(raw)

        record = loc_res.record

        if record.target_type == TargetType.THIS_PC or record.target_type == TargetType.FILE_EXPLORER:
            home_path = Path.home().resolve()
            return record.display_name, home_path

        if record.target_type == TargetType.DRIVE:
            drive_path = Path(record.resolved_path).resolve()
            if not drive_path.exists():
                raise SearchScopeNotFoundError(raw, str(drive_path))
            return record.display_name, drive_path

        # TargetType.KNOWN_FOLDER or TargetType.PATH
        target_path = Path(record.resolved_path).resolve()
        if not target_path.exists():
            raise SearchScopeNotFoundError(raw, str(target_path))

        if not target_path.is_dir():
            raise InvalidSearchScopeError(raw, f"Scope path '{target_path}' is a file, not a directory.")

        # Accessibility check
        try:
            # Probe readability
            _ = os.listdir(target_path)
        except PermissionError as err:
            raise SearchScopeAccessDeniedError(raw, str(err)) from err
        except OSError as err:
            raise SearchScopeNotFoundError(raw, str(err)) from err

        return record.display_name, target_path
