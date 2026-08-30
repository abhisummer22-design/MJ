"""Safety, traversal protection, and path resolution validator for file operations."""

import os
from pathlib import Path
from typing import ClassVar

from mj.tools.system.files.errors import (
    DestinationAlreadyExistsError,
    DestinationParentNotFoundError,
    DirectoryNotEmptyError,
    InvalidPathError,
    PathTraversalError,
    ProtectedPathError,
    SourceAndDestinationSameError,
    SourceNotFoundError,
)
from mj.tools.system.files.models import FileOperationType
from mj.tools.system.locations.models import TargetType
from mj.tools.system.locations.resolver import LocationResolver


class FileOperationValidator:
    """Validates source and destination paths, verifies permissions, and protects critical OS assets."""

    FORBIDDEN_CHARS: ClassVar[set[str]] = {";", "&", "|", "`", "$", "<", ">", "\n", "\r"}

    # Protected Windows and generic system paths
    PROTECTED_SYSTEM_PATHS: ClassVar[set[str]] = {
        # Windows critical roots
        "c:\\",
        "c:/",
        "d:\\",
        "d:/",
        "e:\\",
        "e:/",
        "c:\\windows",
        "c:/windows",
        "c:\\windows\\system32",
        "c:/windows/system32",
        "c:\\windows\\syswow64",
        "c:/windows/syswow64",
        "c:\\program files",
        "c:/program files",
        "c:\\program files (x86)",
        "c:/program files (x86)",
        "c:\\programdata",
        "c:/programdata",
        "c:\\users",
        "c:/users",
        "c:\\recovery",
        "c:/recovery",
        "c:\\boot",
        "c:/boot",
        "c:\\system volume information",
        "c:/system volume information",
        # Generic Unix roots
        "/",
        "/bin",
        "/sbin",
        "/etc",
        "/usr",
        "/usr/bin",
        "/usr/sbin",
        "/lib",
        "/lib64",
        "/var",
        "/sys",
        "/proc",
        "/dev",
        "/root",
    }
    # Protected Windows and generic system directories whose entire subtrees are protected
    PROTECTED_SYSTEM_TREES: ClassVar[set[str]] = {
        "c:\\windows",
        "c:/windows",
        "c:\\program files",
        "c:/program files",
        "c:\\program files (x86)",
        "c:/program files (x86)",
        "c:\\programdata",
        "c:/programdata",
        "c:\\recovery",
        "c:/recovery",
        "c:\\boot",
        "c:/boot",
        "c:\\system volume information",
        "c:/system volume information",
        "/bin",
        "/sbin",
        "/etc",
        "/usr",
        "/lib",
        "/lib64",
        "/sys",
        "/proc",
        "/dev",
    }

    # Protected system files
    PROTECTED_FILENAMES: ClassVar[set[str]] = {
        "pagefile.sys",
        "swapfile.sys",
        "hiberfil.sys",
        "ntuser.dat",
        "bootmgr",
        "bootnxt",
        "desktop.ini",
        "autorun.inf",
        "vmlinuz",
        "initrd.img",
    }

    def __init__(self, location_resolver: LocationResolver | None = None) -> None:
        self.location_resolver = location_resolver or LocationResolver()

    def _check_forbidden_chars(self, path_str: str) -> None:
        """Reject shell injection and control characters."""
        for char in self.FORBIDDEN_CHARS:
            if char in path_str:
                raise InvalidPathError(path_str, f"Forbidden character '{char}' detected in path.")

    def _check_path_traversal(self, path_str: str) -> None:
        """Reject explicit path traversal components ('..')."""
        normalized = path_str.replace("\\", "/")
        parts = normalized.split("/")
        if ".." in parts or "/../" in normalized or normalized.startswith("../") or normalized.endswith("/.."):
            raise PathTraversalError(path_str, "Explicit directory traversal ('..') is strictly prohibited.")

    def is_protected_path(self, path: Path) -> bool:
        """Determine whether a resolved path matches a protected OS system directory or file."""
        norm_str = str(path).lower().rstrip("\\/")
        resolved_str = str(path.resolve()).lower().rstrip("\\/")

        # Check drive roots (e.g. C:, D:)
        if path.resolve() == Path(path.resolve().anchor):
            return True

        # Check direct protected paths
        for prot in self.PROTECTED_SYSTEM_PATHS:
            prot_clean = prot.lower().rstrip("\\/")
            if norm_str == prot_clean or resolved_str == prot_clean:
                return True

        # Check protected tree hierarchies (all children protected)
        for tree in self.PROTECTED_SYSTEM_TREES:
            tree_clean = tree.lower().rstrip("\\/")
            if norm_str == tree_clean or resolved_str == tree_clean:
                return True
            if norm_str.startswith((tree_clean + "\\", tree_clean + "/")):
                return True
            if resolved_str.startswith((tree_clean + "\\", tree_clean + "/")):
                return True

        # Check protected filenames
        return path.name.lower() in self.PROTECTED_FILENAMES


    def resolve_path(self, raw_path: str, is_destination: bool = False) -> Path:
        """Resolve a raw path, alias, known folder, or search reference into an absolute canonical Path."""
        clean = raw_path.strip().strip("'\"`")
        if not clean:
            raise InvalidPathError(raw_path, "Path cannot be empty.")

        self._check_forbidden_chars(clean)
        self._check_path_traversal(clean)

        # 1. Check known folder resolution via LocationResolver
        loc_res = self.location_resolver.resolve(clean)
        if loc_res.resolved and loc_res.record and loc_res.record.target_type != TargetType.THIS_PC:
            candidate = Path(loc_res.record.resolved_path)
            if candidate.is_absolute():
                return candidate.resolve()

        # 2. Check direct path expansion
        expanded = os.path.expanduser(os.path.expandvars(clean))
        candidate_path = Path(expanded)

        if candidate_path.is_absolute():
            return candidate_path.resolve()

        # 3. If relative path, resolve against current working directory or user home
        return (Path.cwd() / candidate_path).resolve()

    def validate_operation(
        self,
        operation: FileOperationType,
        source_raw: str,
        destination_raw: str | None = None,
        overwrite_authorized: bool = False,
        force: bool = False,
    ) -> tuple[Path, Path | None]:
        """Validate and resolve source and destination paths according to operation constraints.

        Args:
            operation: File operation type ('rename', 'copy', 'move', 'delete')
            source_raw: Raw source path string or alias
            destination_raw: Raw destination path string or alias
            overwrite_authorized: Whether explicit user confirmation authorized overwrite
            force: Deprecated alias (ignored unless overwrite_authorized is also True)

        Returns:
            Tuple of (resolved_source_path, resolved_destination_path).
        """
        # 1. Source Resolution & Validation
        source_path = self.resolve_path(source_raw)

        if not source_path.exists():
            raise SourceNotFoundError(str(source_path))

        if self.is_protected_path(source_path):
            raise ProtectedPathError(str(source_path))

        # 2. Operation-Specific Destination Handling
        if operation == FileOperationType.DELETE:
            # Delete operation requires no destination
            # Check directory non-empty constraint
            if source_path.is_dir():
                try:
                    if any(source_path.iterdir()):
                        raise DirectoryNotEmptyError(str(source_path))
                except PermissionError as err:
                    from mj.tools.system.files.errors import FileAccessDeniedError

                    raise FileAccessDeniedError(str(source_path), str(err)) from err

            return source_path, None

        # Rename, Copy, Move require a destination
        if not destination_raw or not destination_raw.strip():
            raise InvalidPathError("<empty>", f"Operation '{operation.value}' requires a destination argument.")

        dest_raw_clean = destination_raw.strip().strip("'\"`")
        self._check_forbidden_chars(dest_raw_clean)
        self._check_path_traversal(dest_raw_clean)

        # 3. Resolve destination path based on operation semantics
        if operation == FileOperationType.RENAME:
            # For rename: if destination is a simple filename without path separators, place in same parent
            if "/" not in dest_raw_clean and "\\" not in dest_raw_clean:
                dest_path = (source_path.parent / dest_raw_clean).resolve()
            else:
                dest_path = self.resolve_path(dest_raw_clean, is_destination=True)

            if not dest_path.parent.exists():
                raise DestinationParentNotFoundError(str(dest_path.parent))

        elif operation in (FileOperationType.COPY, FileOperationType.MOVE):
            dest_candidate = self.resolve_path(dest_raw_clean, is_destination=True)
            if self.is_protected_path(dest_candidate):
                raise ProtectedPathError(str(dest_candidate))

            if dest_candidate.exists() and dest_candidate.is_dir():

                # Destination is an existing folder: copy/move into folder preserving source name
                dest_path = (dest_candidate / source_path.name).resolve()
            else:
                # Destination is a target filepath or non-existent folder
                dest_path = dest_candidate
                if not dest_path.parent.exists():
                    raise DestinationParentNotFoundError(str(dest_path.parent))
        else:
            dest_path = self.resolve_path(dest_raw_clean, is_destination=True)

        # 4. Protected Path Check for Destination (Can NEVER be bypassed by overwrite authorization)
        if self.is_protected_path(dest_path):
            raise ProtectedPathError(str(dest_path))

        # 5. Same-Path Protection
        if source_path.resolve() == dest_path.resolve():
            raise SourceAndDestinationSameError(str(source_path))

        # 6. Collision Check (Destination Already Exists)
        if dest_path.exists():
            # Directory collision: cannot silently overwrite or merge directory targets
            if dest_path.is_dir():
                raise DestinationAlreadyExistsError(
                    str(dest_path),
                    message=f"Destination '{dest_path}' is an existing directory. Overwrite requires explicit handling.",
                )

            # File collision: Requires explicit backend authorization
            if not overwrite_authorized:
                raise DestinationAlreadyExistsError(str(dest_path))

        return source_path, dest_path

