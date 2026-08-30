"""Controlled CreateFolderTool implementation."""

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool


class CreateFolderArgs(BaseModel):
    """Schema for system.create_folder arguments."""

    name: str = Field(..., min_length=1, description="Name of directory to create (e.g. 'MJ')")
    path: str = Field(
        default="Downloads",
        description="Target parent folder (e.g. 'Downloads', 'Documents', 'Desktop', or workspace relative)",
    )


class CreateFolderTool(BaseTool):
    """Creates directories in user locations with strict traversal prevention."""

    name = "system.create_folder"
    description = "Create a directory in an authorized user location"
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = CreateFolderArgs
    default_timeout_seconds = 10.0

    def _resolve_base_path(self, parent_name: str) -> Path:
        """Map standard alias to user directory path."""
        home = Path.home()
        clean = parent_name.strip().lower()

        if clean in {"downloads", "download"}:
            return home / "Downloads"
        if clean in {"documents", "docs", "document"}:
            return home / "Documents"
        if clean in {"desktop"}:
            return home / "Desktop"
        if clean in {"music"}:
            return home / "Music"
        if clean in {"videos"}:
            return home / "Videos"
        if clean in {"pictures"}:
            return home / "Pictures"

        # If given explicit absolute path without traversal, use directly
        p = Path(parent_name)
        if p.is_absolute() and ".." not in parent_name:
            return p

        # Default to current project folder if safe relative path
        if not p.is_absolute() and ".." not in parent_name:
            return Path.cwd() / parent_name

        return home / "Downloads"

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate path security and create directory."""
        folder_name = arguments.get("name", "").strip()
        parent_loc = arguments.get("path", "Downloads").strip()

        if not folder_name:
            raise ToolArgumentInvalidError(self.name, "Folder name cannot be empty.")

        # Traversal and illegal character guard
        if ".." in folder_name or ".." in parent_loc:
            raise ToolArgumentInvalidError(self.name, "Directory traversal ('..') is strictly forbidden.")

        for illegal in ["<", ">", ":", '"', "|", "?", "*"]:
            if illegal in folder_name:
                raise ToolArgumentInvalidError(self.name, f"Folder name contains invalid character: {illegal}")

        base_dir = self._resolve_base_path(parent_loc)
        target_dir = base_dir / folder_name

        if dry_run:
            return {
                "dry_run": True,
                "folder_name": folder_name,
                "target_path": str(target_dir),
                "status": "ready_to_create",
            }

        try:
            already_existed = target_dir.exists()
            target_dir.mkdir(parents=True, exist_ok=True)
            return {
                "name": folder_name,
                "path": str(target_dir),
                "created": True,
                "already_existed": already_existed,
            }
        except Exception as e:
            raise ToolExecutionFailedError(self.name, f"Failed to create directory '{target_dir}': {e}") from e
