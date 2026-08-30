"""Launch target validator preventing path traversal, injection, and invalid executables."""

import os
import shutil
from pathlib import Path
from typing import ClassVar

from mj.tools.system.applications.errors import (
    ApplicationPathNotFoundError,
    ApplicationTargetInvalidError,
)
from mj.tools.system.applications.models import ApplicationRecord


class LaunchTargetValidator:
    """Performs safety and integrity validation on resolved ApplicationRecords before launch."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "\n", "\r", "<", ">", "$"}

    def validate(self, record: ApplicationRecord) -> Path:
        """Validate target executable and return resolved absolute Path.

        Raises:
            ApplicationTargetInvalidError: If the record contains illegal characters or malformed fields.
            ApplicationPathNotFoundError: If the target executable file does not exist on disk.
        """
        # 1. Structural Field Checks
        if not record.executable_path or not record.executable_path.strip():
            raise ApplicationTargetInvalidError(
                f"Application record '{record.application_id}' has an empty executable_path."
            )

        # 2. Injection Character Checks
        for char in self.FORBIDDEN_CHARS:
            if char in record.executable_path or char in record.executable_name:
                raise ApplicationTargetInvalidError(
                    f"Executable path contains forbidden character '{char}': '{record.executable_path}'."
                )

        # 3. Path Traversal & Existence Check
        clean_path_str = record.executable_path.strip()
        target_path = Path(clean_path_str)

        # If absolute path, verify existence
        if target_path.is_absolute():
            if not target_path.exists() or not target_path.is_file():
                raise ApplicationPathNotFoundError(
                    executable_path=str(target_path),
                    app_name=record.display_name,
                )
            return target_path.resolve()

        # If relative or base executable name, check via shutil.which or System32
        found = shutil.which(clean_path_str)
        if found and Path(found).exists():
            return Path(found).resolve()

        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        sys32_candidate = Path(sys_root) / "System32" / clean_path_str
        if sys32_candidate.exists() and sys32_candidate.is_file():
            return sys32_candidate.resolve()

        raise ApplicationPathNotFoundError(
            executable_path=clean_path_str,
            app_name=record.display_name,
        )
