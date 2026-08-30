"""Search provider protocol and Windows / Fake filesystem search implementations."""

import asyncio
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, Protocol

from mj.tools.system.search.errors import (
    SearchError,
    SearchScopeAccessDeniedError,
    SearchTimeoutError,
)
from mj.tools.system.search.models import SearchResultItem


class FileSearchProvider(Protocol):
    """Protocol contract for filesystem search implementations."""

    async def search(
        self,
        root_path: Path,
        query: str,
        file_type: str = "both",
        extension: str | None = None,
        max_results: int = 50,
        timeout_seconds: float = 10.0,
        max_depth: int | None = None,
    ) -> list[SearchResultItem]:
        """Perform a bounded search under root_path."""
        ...


class WindowsFileSearchProvider:
    """Safe, bounded Windows filesystem search provider traversing directories with strict limits."""

    IGNORED_DIRS: ClassVar[set[str]] = {
        "$recycle.bin",
        "system volume information",
        "recovery",
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "appdata",
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".pytest_cache",
        ".ruff_cache",
    }

    def __init__(self, max_scanned_items: int = 10000) -> None:
        self.max_scanned_items = max_scanned_items

    def _determine_max_depth(self, root_path: Path, user_max_depth: int | None) -> int:
        """Select safe traversal depth based on root location."""
        if user_max_depth is not None and user_max_depth > 0:
            return min(user_max_depth, 8)

        # Drive root like C:\ or D:\
        if root_path.anchor and str(root_path).rstrip("\\/") == str(root_path.anchor).rstrip("\\/"):
            return 2

        # User Home Profile root like C:\Users\Username
        if root_path == Path.home().resolve():
            return 3

        # Normal directory
        return 5

    def _scan_directory(
        self,
        root_path: Path,
        query_lower: str,
        query_ext: str | None,
        file_type: str,
        extension_filter: str | None,
        max_results: int,
        deadline: float,
        max_depth: int,
    ) -> list[SearchResultItem]:
        """Synchronous bounded depth-first directory scan."""
        results: list[SearchResultItem] = []
        scanned_count = 0

        # Stack contains tuples of (current_path, current_depth)
        stack: list[tuple[Path, int]] = [(root_path, 0)]
        seen_dirs: set[str] = {str(root_path).lower()}

        target_ext = extension_filter.lower() if extension_filter else query_ext

        while stack:
            if time.monotonic() > deadline:
                break
            if len(results) >= max_results * 3:  # Gather enough candidates for ranking
                break
            if scanned_count >= self.max_scanned_items:
                break

            current_dir, depth = stack.pop()

            try:
                with os.scandir(current_dir) as entries:
                    subdirs: list[Path] = []
                    for entry in entries:
                        if time.monotonic() > deadline:
                            break
                        scanned_count += 1
                        if scanned_count >= self.max_scanned_items:
                            break

                        name = entry.name
                        name_lower = name.lower()

                        try:
                            is_file = entry.is_file(follow_symlinks=False)
                            is_dir = entry.is_dir(follow_symlinks=False)
                        except (PermissionError, OSError):
                            continue

                        # Check if directory should be ignored
                        if is_dir:
                            if name_lower in self.IGNORED_DIRS or name_lower.startswith("."):
                                continue
                            if depth < max_depth:
                                dir_path = Path(entry.path)
                                norm_dir_str = str(dir_path).lower()
                                if norm_dir_str not in seen_dirs:
                                    seen_dirs.add(norm_dir_str)
                                    subdirs.append(dir_path)

                        # Match filtering
                        matches_type = False
                        if file_type == "both" or file_type == "file" and is_file or file_type == "folder" and is_dir:
                            matches_type = True

                        if not matches_type:
                            continue

                        # Extension filter
                        ext = Path(name).suffix.lower() if is_file else None
                        if target_ext and (is_dir or ext != target_ext):
                            continue

                        # Name match evaluation
                        matches_name = False
                        if query_lower == "*" or not query_lower or query_lower in name_lower or is_file and query_lower in Path(name).stem.lower():
                            matches_name = True

                        if matches_name:
                            # Gather stats safely
                            size_bytes = None
                            created_iso = None
                            modified_iso = None
                            try:
                                stat_res = entry.stat(follow_symlinks=False)
                                if is_file:
                                    size_bytes = stat_res.st_size
                                created_iso = datetime.fromtimestamp(stat_res.st_ctime, tz=UTC).isoformat()
                                modified_iso = datetime.fromtimestamp(stat_res.st_mtime, tz=UTC).isoformat()
                            except (PermissionError, OSError):
                                pass

                            res_id = f"item_{len(results) + 1}"
                            norm_path = str(Path(entry.path).resolve())
                            item = SearchResultItem(
                                result_id=res_id,
                                name=name,
                                path=norm_path,
                                type="file" if is_file else "folder",
                                extension=ext,
                                size=size_bytes,
                                created_at=created_iso,
                                modified_at=modified_iso,
                                source="windows_filesystem",
                                confidence=1.0,
                                verified=True,
                            )
                            results.append(item)

                    # Add subdirectories to stack for deeper traversal
                    for sd in reversed(subdirs):
                        stack.append((sd, depth + 1))

            except (PermissionError, OSError):
                continue

        return results

    async def search(
        self,
        root_path: Path,
        query: str,
        file_type: str = "both",
        extension: str | None = None,
        max_results: int = 50,
        timeout_seconds: float = 10.0,
        max_depth: int | None = None,
    ) -> list[SearchResultItem]:
        """Perform asynchronous bounded search using background thread."""
        if not root_path.exists():
            return []

        depth_limit = self._determine_max_depth(root_path, max_depth)
        deadline = time.monotonic() + timeout_seconds

        query_clean = query.strip()
        query_ext = None
        if "." in query_clean and not query_clean.startswith("."):
            ext_candidate = f".{query_clean.split('.')[-1].lower()}"
            if len(ext_candidate) <= 6:
                query_ext = ext_candidate

        query_lower = query_clean.lower()

        try:
            return await asyncio.to_thread(
                self._scan_directory,
                root_path=root_path,
                query_lower=query_lower,
                query_ext=query_ext,
                file_type=file_type,
                extension_filter=extension,
                max_results=max_results,
                deadline=deadline,
                max_depth=depth_limit,
            )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            raise SearchError(f"Error scanning directory '{root_path}': {err}") from err


class FakeFileSearchProvider:
    """Configurable mock search provider for deterministic testing."""

    def __init__(self, mock_items: list[SearchResultItem] | None = None) -> None:
        self.mock_items = mock_items or []
        self.should_timeout: bool = False
        self.should_fail_permission: bool = False
        self.should_fail_general: bool = False

    async def search(
        self,
        root_path: Path,
        query: str,
        file_type: str = "both",
        extension: str | None = None,
        max_results: int = 50,
        timeout_seconds: float = 10.0,
        max_depth: int | None = None,
    ) -> list[SearchResultItem]:
        """Return filtered mock search items."""
        if self.should_fail_permission:
            raise SearchScopeAccessDeniedError(str(root_path), "Mock permission denied")
        if self.should_timeout:
            raise SearchTimeoutError(str(root_path), query, timeout_seconds)
        if self.should_fail_general:
            raise SearchError(f"Mock search failure on '{root_path}'")

        q_lower = query.lower().strip()
        ext_filter = extension.lower() if extension else None

        results = []
        for item in self.mock_items:
            # Type filter
            if file_type != "both" and item.type != file_type:
                continue

            # Extension filter
            if ext_filter and (item.type != "file" or item.extension != ext_filter):
                continue

            # Query match
            if q_lower != "*" and q_lower not in item.name.lower() and q_lower not in item.path.lower():
                continue

            results.append(item.model_copy(deep=True))

        return results[:max_results]
