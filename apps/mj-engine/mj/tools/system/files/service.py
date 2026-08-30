"""High-level service orchestrating controlled filesystem operations, validation, and verification."""

import asyncio
import time
from pathlib import Path
from typing import Any

from mj.core.logging import get_logger
from mj.tools.system.files.errors import (
    FileOperationError,
    FileOperationTimeoutError,
)
from mj.tools.system.files.models import (
    FileOperationArgs,
    FileOperationResultData,
    FileOperationStatus,
    FileOperationType,
)
from mj.tools.system.files.provider import (
    BaseFileOperationProvider,
    NativeFileOperationProvider,
)
from mj.tools.system.files.validator import FileOperationValidator
from mj.tools.system.files.verifier import FileOperationVerifier

logger = get_logger("mj.tools.system.files.service")


class FileOperationService:
    """Service coordinating validation, safety checks, execution, and verification for file operations."""

    def __init__(
        self,
        provider: BaseFileOperationProvider | None = None,
        validator: FileOperationValidator | None = None,
        verifier: FileOperationVerifier | None = None,
        default_timeout_seconds: float = 10.0,
    ) -> None:
        self.provider = provider or NativeFileOperationProvider()
        self.validator = validator or FileOperationValidator()
        self.verifier = verifier or FileOperationVerifier(provider=self.provider)
        self.default_timeout_seconds = default_timeout_seconds

    async def execute_action(
        self,
        operation: FileOperationType | str,
        source: str,
        destination: str | None = None,
        overwrite_authorized: bool = False,
        force: bool = False,
        dry_run: bool = False,
        timeout_seconds: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> FileOperationResultData:
        """Execute a validated and verified file operation with overwrite authorization enforcement."""
        # 1. Normalize operation enum
        if isinstance(operation, str):
            args_obj = FileOperationArgs(
                operation=operation,
                source=source,
                destination=destination,
                force=force,
                overwrite_authorized=overwrite_authorized,
                dry_run=dry_run,
            )
            op_enum = args_obj.operation
        else:
            op_enum = operation

        effective_timeout = timeout_seconds or self.default_timeout_seconds
        start_time = time.perf_counter()
        effective_auth = bool(overwrite_authorized)

        # 2. Path Validation & Resolution
        src_path, dst_path = self.validator.validate_operation(
            operation=op_enum,
            source_raw=source,
            destination_raw=destination,
            overwrite_authorized=effective_auth,
        )

        dest_existed_before = dst_path.exists() if dst_path else False

        # 3. Handle Dry-Run Simulation
        if dry_run:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            is_dir = src_path.is_dir() if src_path.exists() else False
            size = None if is_dir or not src_path.exists() else src_path.stat().st_size

            return FileOperationResultData(
                operation=op_enum.value,
                source=str(src_path),
                destination=str(dst_path) if dst_path else None,
                source_exists_before=True,
                source_exists_after=op_enum == FileOperationType.COPY,
                destination_exists_after=True if dst_path else None,
                overwritten=dest_existed_before and effective_auth,
                is_directory=is_dir,
                size_bytes=size,
                status=FileOperationStatus.DRY_RUN.value,
                verified=True,
                message=f"[Dry-Run] Validated plan to {op_enum.value} '{src_path.name}'"
                + (f" to '{dst_path}'" if dst_path else ".")
                + (f" [Overwrite Authorized: {effective_auth}]" if dest_existed_before else ""),
                evidence=f"[Dry-Run] Path preconditions validated for {op_enum.value}",
                execution_time_ms=round(duration_ms, 2),
                metadata=metadata or {},
            )

        # 4. Close-to-Execution TOCTOU Revalidation
        from mj.tools.system.files.errors import (
            DestinationAlreadyExistsError,
            ProtectedPathError,
            SourceNotFoundError,
        )

        if not src_path.exists():
            raise SourceNotFoundError(str(src_path))

        if dst_path:
            if self.validator.is_protected_path(dst_path):
                raise ProtectedPathError(str(dst_path))

            if dst_path.exists():
                if dst_path.is_dir():
                    raise DestinationAlreadyExistsError(
                        str(dst_path),
                        message=f"Destination '{dst_path}' is an existing directory. Overwrite requires explicit handling.",
                    )
                if not effective_auth:
                    raise DestinationAlreadyExistsError(str(dst_path))

        # 5. Execute within timeout boundary
        try:
            result = await asyncio.wait_for(
                self._dispatch_operation(op_enum, src_path, dst_path),
                timeout=effective_timeout,
            )
        except TimeoutError as err:
            raise FileOperationTimeoutError(op_enum.value, effective_timeout) from err

        result.overwritten = dest_existed_before and effective_auth

        # 6. Verify Post-Condition
        verified, evidence = await self.verifier.verify_operation(
            operation=op_enum,
            source=src_path,
            destination=dst_path,
        )
        result.verified = verified
        if evidence:
            result.evidence = evidence

        if metadata:
            result.metadata.update(metadata)

        return result


    async def _dispatch_operation(
        self,
        operation: FileOperationType,
        source_path: Path,
        destination_path: Path | None,
    ) -> FileOperationResultData:
        """Dispatch operation to underlying provider."""
        if operation == FileOperationType.RENAME:
            assert destination_path is not None
            return await self.provider.rename(source_path, destination_path)

        elif operation == FileOperationType.COPY:
            assert destination_path is not None
            return await self.provider.copy(source_path, destination_path)

        elif operation == FileOperationType.MOVE:
            assert destination_path is not None
            return await self.provider.move(source_path, destination_path)

        elif operation == FileOperationType.DELETE:
            return await self.provider.delete(source_path)

        raise FileOperationError(f"Unsupported operation '{operation}'")
