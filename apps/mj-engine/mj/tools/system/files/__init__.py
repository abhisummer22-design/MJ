"""Controlled File Operations package for MJ Personal AI Assistant (Phase 2.12)."""

from mj.tools.system.files.errors import (
    DestinationAlreadyExistsError,
    DestinationParentNotFoundError,
    DirectoryNotEmptyError,
    FileAccessDeniedError,
    FileOperationError,
    FileOperationTimeoutError,
    FileOperationVerificationFailedError,
    InvalidPathError,
    PathTraversalError,
    ProtectedPathError,
    SourceAndDestinationSameError,
    SourceNotFoundError,
)
from mj.tools.system.files.models import (
    FileOperationArgs,
    FileOperationResultData,
    FileOperationStatus,
    FileOperationType,
)
from mj.tools.system.files.provider import (
    BaseFileOperationProvider,
    FakeFileOperationProvider,
    NativeFileOperationProvider,
)
from mj.tools.system.files.service import FileOperationService
from mj.tools.system.files.validator import FileOperationValidator
from mj.tools.system.files.verifier import FileOperationVerifier

__all__ = [
    "BaseFileOperationProvider",
    "DestinationAlreadyExistsError",
    "DestinationParentNotFoundError",
    "DirectoryNotEmptyError",
    "FakeFileOperationProvider",
    "FileAccessDeniedError",
    "FileOperationArgs",
    "FileOperationError",
    "FileOperationResultData",
    "FileOperationService",
    "FileOperationStatus",
    "FileOperationTimeoutError",
    "FileOperationType",
    "FileOperationValidator",
    "FileOperationVerificationFailedError",
    "FileOperationVerifier",
    "InvalidPathError",
    "NativeFileOperationProvider",
    "PathTraversalError",
    "ProtectedPathError",
    "SourceAndDestinationSameError",
    "SourceNotFoundError",
]
