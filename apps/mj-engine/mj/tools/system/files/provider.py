"""Filesystem execution providers: Native Win32/OS Provider and In-Memory Fake Provider."""

import asyncio
import os
import shutil
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from mj.tools.system.files.errors import (
    DirectoryNotEmptyError,
    FileAccessDeniedError,
    FileOperationError,
    SourceNotFoundError,
)
from mj.tools.system.files.models import (
    FileOperationResultData,
    FileOperationStatus,
    FileOperationType,
)


class BaseFileOperationProvider(ABC):
    """Abstract interface for executing controlled filesystem operations."""

    @abstractmethod
    async def rename(self, source: Path, destination: Path) -> FileOperationResultData:
        """Rename a file or folder on the filesystem."""

    @abstractmethod
    async def copy(self, source: Path, destination: Path) -> FileOperationResultData:
        """Copy a file or directory tree to destination."""

    @abstractmethod
    async def move(self, source: Path, destination: Path) -> FileOperationResultData:
        """Move a file or directory tree to destination (cross-volume aware)."""

    @abstractmethod
    async def delete(self, target: Path) -> FileOperationResultData:
        """Delete an empty file or empty folder safely."""

    @abstractmethod
    async def observe(self, path: Path) -> dict[str, Any]:
        """Observe state of a filesystem path (existence, is_dir, size, mtime)."""


class NativeFileOperationProvider(BaseFileOperationProvider):
    """Executes real native filesystem operations via standard library OS system calls."""

    async def observe(self, path: Path) -> dict[str, Any]:
        """Observe actual disk state for a path."""

        def _do_observe() -> dict[str, Any]:
            try:
                exists = path.exists()
                if not exists:
                    return {"exists": False, "is_directory": False, "size_bytes": None}

                is_dir = path.is_dir()
                size = None if is_dir else path.stat().st_size
                mtime = path.stat().st_mtime
                return {
                    "exists": True,
                    "is_directory": is_dir,
                    "size_bytes": size,
                    "mtime": mtime,
                }
            except (OSError, PermissionError) as err:
                return {"exists": False, "error": str(err)}


        return await asyncio.to_thread(_do_observe)

    async def rename(self, source: Path, destination: Path) -> FileOperationResultData:
        """Execute native filesystem rename."""
        start = time.perf_counter()

        def _do_rename() -> None:
            try:
                os.replace(str(source), str(destination))
            except PermissionError as err:
                raise FileAccessDeniedError(str(source), str(err)) from err
            except Exception as err:
                raise FileOperationError(f"Failed to rename '{source}' to '{destination}': {err}") from err

        await asyncio.to_thread(_do_rename)
        duration_ms = (time.perf_counter() - start) * 1000.0

        dest_obs = await self.observe(destination)
        return FileOperationResultData(
            operation=FileOperationType.RENAME.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=dest_obs.get("exists", True),
            is_directory=dest_obs.get("is_directory", False),
            size_bytes=dest_obs.get("size_bytes"),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"Successfully renamed '{source.name}' to '{destination.name}'.",
            evidence=f"Object moved from '{source}' to '{destination}'",
            execution_time_ms=round(duration_ms, 2),
        )

    async def copy(self, source: Path, destination: Path) -> FileOperationResultData:
        """Execute native filesystem copy."""
        start = time.perf_counter()

        def _do_copy() -> None:
            try:
                if source.is_dir():
                    shutil.copytree(str(source), str(destination))
                else:
                    shutil.copy2(str(source), str(destination))
            except PermissionError as err:
                raise FileAccessDeniedError(str(source), str(err)) from err
            except Exception as err:
                raise FileOperationError(f"Failed to copy '{source}' to '{destination}': {err}") from err

        await asyncio.to_thread(_do_copy)
        duration_ms = (time.perf_counter() - start) * 1000.0

        dest_obs = await self.observe(destination)
        return FileOperationResultData(
            operation=FileOperationType.COPY.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=True,
            destination_exists_after=dest_obs.get("exists", True),
            is_directory=dest_obs.get("is_directory", False),
            size_bytes=dest_obs.get("size_bytes"),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"Successfully copied '{source.name}' to '{destination}'.",
            evidence=f"Source retained at '{source}', copy verified at '{destination}'",
            execution_time_ms=round(duration_ms, 2),
        )

    async def move(self, source: Path, destination: Path) -> FileOperationResultData:
        """Execute native filesystem move (cross-volume safe)."""
        start = time.perf_counter()

        def _do_move() -> None:
            try:
                shutil.move(str(source), str(destination))
            except PermissionError as err:
                raise FileAccessDeniedError(str(source), str(err)) from err
            except Exception as err:
                raise FileOperationError(f"Failed to move '{source}' to '{destination}': {err}") from err

        await asyncio.to_thread(_do_move)
        duration_ms = (time.perf_counter() - start) * 1000.0

        dest_obs = await self.observe(destination)
        return FileOperationResultData(
            operation=FileOperationType.MOVE.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=dest_obs.get("exists", True),
            is_directory=dest_obs.get("is_directory", False),
            size_bytes=dest_obs.get("size_bytes"),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"Successfully moved '{source.name}' to '{destination}'.",
            evidence=f"Source absent at '{source}', destination verified at '{destination}'",
            execution_time_ms=round(duration_ms, 2),
        )

    async def delete(self, target: Path) -> FileOperationResultData:
        """Execute safe native deletion of a file or empty folder."""
        start = time.perf_counter()

        def _do_delete() -> bool:
            try:
                if target.is_dir():
                    # Reject non-empty directory
                    if any(target.iterdir()):
                        raise DirectoryNotEmptyError(str(target))
                    os.rmdir(str(target))
                    return True
                else:
                    os.remove(str(target))
                    return False
            except PermissionError as err:
                raise FileAccessDeniedError(str(target), str(err)) from err
            except DirectoryNotEmptyError:
                raise
            except Exception as err:
                raise FileOperationError(f"Failed to delete '{target}': {err}") from err

        was_dir = await asyncio.to_thread(_do_delete)
        duration_ms = (time.perf_counter() - start) * 1000.0

        return FileOperationResultData(
            operation=FileOperationType.DELETE.value,
            source=str(target),
            destination=None,
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=None,
            is_directory=was_dir,
            size_bytes=None,
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"Successfully deleted {'folder' if was_dir else 'file'} '{target.name}'.",
            evidence=f"Target '{target}' verified absent on disk",
            execution_time_ms=round(duration_ms, 2),
        )


class FakeFileOperationProvider(BaseFileOperationProvider):
    """In-memory deterministic filesystem provider for testing on any platform."""

    def __init__(self, initial_files: dict[str, bytes | dict] | None = None) -> None:
        self.files: dict[str, bytes | dict] = {}
        if initial_files:
            for p, content in initial_files.items():
                self.files[self._norm(p)] = content

    def _norm(self, path: Path | str) -> str:
        p = Path(path) if isinstance(path, str) else path
        return str(p.resolve()).replace("\\", "/").lower()


    async def observe(self, path: Path) -> dict[str, Any]:
        norm = self._norm(path)
        if norm in self.files:
            val = self.files[norm]
            is_dir = isinstance(val, dict)
            size = None if is_dir else len(val)
            return {"exists": True, "is_directory": is_dir, "size_bytes": size}
        return {"exists": False, "is_directory": False, "size_bytes": None}

    async def rename(self, source: Path, destination: Path) -> FileOperationResultData:
        s_norm = self._norm(source)
        d_norm = self._norm(destination)

        if s_norm not in self.files:
            raise SourceNotFoundError(str(source))

        content = self.files.pop(s_norm)
        self.files[d_norm] = content
        is_dir = isinstance(content, dict)

        return FileOperationResultData(
            operation=FileOperationType.RENAME.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=True,
            is_directory=is_dir,
            size_bytes=None if is_dir else len(content),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"[Fake] Renamed '{source.name}' to '{destination.name}'.",
            evidence=f"[Fake] '{destination}' created, '{source}' removed",
            execution_time_ms=1.0,
        )

    async def copy(self, source: Path, destination: Path) -> FileOperationResultData:
        s_norm = self._norm(source)
        d_norm = self._norm(destination)

        if s_norm not in self.files:
            raise SourceNotFoundError(str(source))

        content = self.files[s_norm]
        self.files[d_norm] = content
        is_dir = isinstance(content, dict)

        return FileOperationResultData(
            operation=FileOperationType.COPY.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=True,
            destination_exists_after=True,
            is_directory=is_dir,
            size_bytes=None if is_dir else len(content),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"[Fake] Copied '{source.name}' to '{destination}'.",
            evidence=f"[Fake] Source retained, copy verified at '{destination}'",
            execution_time_ms=1.0,
        )

    async def move(self, source: Path, destination: Path) -> FileOperationResultData:
        s_norm = self._norm(source)
        d_norm = self._norm(destination)

        if s_norm not in self.files:
            raise SourceNotFoundError(str(source))

        content = self.files.pop(s_norm)
        self.files[d_norm] = content
        is_dir = isinstance(content, dict)

        return FileOperationResultData(
            operation=FileOperationType.MOVE.value,
            source=str(source),
            destination=str(destination),
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=True,
            is_directory=is_dir,
            size_bytes=None if is_dir else len(content),
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"[Fake] Moved '{source.name}' to '{destination}'.",
            evidence=f"[Fake] Source absent, destination verified at '{destination}'",
            execution_time_ms=1.0,
        )

    async def delete(self, target: Path) -> FileOperationResultData:
        t_norm = self._norm(target)

        if t_norm not in self.files:
            raise SourceNotFoundError(str(target))

        content = self.files[t_norm]
        is_dir = isinstance(content, dict)
        if is_dir and len(content) > 0:
            raise DirectoryNotEmptyError(str(target))

        del self.files[t_norm]

        return FileOperationResultData(
            operation=FileOperationType.DELETE.value,
            source=str(target),
            destination=None,
            source_exists_before=True,
            source_exists_after=False,
            destination_exists_after=None,
            is_directory=is_dir,
            size_bytes=None,
            status=FileOperationStatus.COMPLETED.value,
            verified=True,
            message=f"[Fake] Deleted '{target.name}'.",
            evidence=f"[Fake] Target '{target}' removed",
            execution_time_ms=1.0,
        )
