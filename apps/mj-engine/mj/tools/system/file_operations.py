"""Controlled File Operations Tool implementing system.file_operations (Phase 2.12)."""

from typing import Any

from pydantic import BaseModel, Field

from mj.domain.enums import RiskLevel
from mj.execution.errors import (
    PermissionDeniedExecutionError,
    ToolArgumentInvalidError,
    ToolExecutionFailedError,
)
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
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
)
from mj.tools.system.files.service import FileOperationService


class FileOperationsTool(BaseTool):
    """Controlled tool for performing safe filesystem operations: rename, copy, move, and delete."""

    name = "system.file_operations"
    description = (
        "Execute safe, verified local filesystem operations: 'rename', 'copy', 'move', or 'delete'. "
        "Strictly enforces path validation, traversal prevention, and protected OS directory guards."
    )
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = FileOperationArgs
    default_timeout_seconds = 10.0

    def __init__(self, service: FileOperationService | None = None) -> None:
        self.service = service or FileOperationService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate input arguments, enforce safety policies, and execute file operation."""
        # 1. Parse and validate arguments against schema
        try:
            parsed_args = FileOperationArgs.model_validate(arguments)
        except Exception as err:
            raise ToolArgumentInvalidError(self.name, f"Invalid file operation arguments: {err}") from err

        effective_dry_run = dry_run or parsed_args.dry_run
        overwrite_auth = bool(context.overwrite_authorized)

        try:
            result_data: FileOperationResultData = await self.service.execute_action(
                operation=parsed_args.operation,
                source=parsed_args.source,
                destination=parsed_args.destination,
                overwrite_authorized=overwrite_auth,
                force=False,
                dry_run=effective_dry_run,
                timeout_seconds=self.default_timeout_seconds,
                metadata={
                    "request_id": context.request_id,
                    "session_id": context.session_id,
                    "task_id": context.task_id,
                    "confirmation_id": context.confirmation_id,
                },
            )
            return result_data.model_dump()


        except (
            SourceNotFoundError,
            DestinationAlreadyExistsError,
            SourceAndDestinationSameError,
            DestinationParentNotFoundError,
            DirectoryNotEmptyError,
            InvalidPathError,
            PathTraversalError,
        ) as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err

        except (ProtectedPathError, FileAccessDeniedError) as err:
            raise PermissionDeniedExecutionError(self.name, err.message) from err

        except FileOperationTimeoutError as err:
            raise ToolExecutionFailedError(self.name, err.message, error_code="OPERATION_TIMEOUT") from err

        except FileOperationVerificationFailedError as err:
            raise ToolExecutionFailedError(self.name, err.message, error_code="VERIFICATION_FAILED") from err

        except FileOperationError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err

        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected file operation failure: {err}") from err


class RenameFileArgs(BaseModel):
    """Schema for system.rename_file arguments."""

    source: str = Field(..., description="Source file or folder path to rename")
    destination: str = Field(..., description="New filename or destination path")
    force: bool = Field(default=False, description="Whether to overwrite existing destination")
    dry_run: bool = Field(default=False, description="Simulate without mutating")


class RenameFileTool(BaseTool):
    """Convenience tool for renaming a file or folder."""

    name = "system.rename_file"
    description = "Rename a file or directory on the local filesystem"
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = RenameFileArgs
    default_timeout_seconds = 10.0

    def __init__(self, service: FileOperationService | None = None) -> None:
        self.service = service or FileOperationService()
        self._parent_tool = FileOperationsTool(service=self.service)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["operation"] = "rename"
        return await self._parent_tool.execute(context, args, dry_run=dry_run)


class CopyFileArgs(BaseModel):
    """Schema for system.copy_file arguments."""

    source: str = Field(..., description="Source file or folder path to copy")
    destination: str = Field(..., description="Destination directory or target path")
    force: bool = Field(default=False, description="Whether to overwrite existing destination")
    dry_run: bool = Field(default=False, description="Simulate without mutating")


class CopyFileTool(BaseTool):
    """Convenience tool for copying a file or folder."""

    name = "system.copy_file"
    description = "Copy a file or directory to a destination folder or path"
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = CopyFileArgs
    default_timeout_seconds = 10.0

    def __init__(self, service: FileOperationService | None = None) -> None:
        self.service = service or FileOperationService()
        self._parent_tool = FileOperationsTool(service=self.service)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["operation"] = "copy"
        return await self._parent_tool.execute(context, args, dry_run=dry_run)


class MoveFileArgs(BaseModel):
    """Schema for system.move_file arguments."""

    source: str = Field(..., description="Source file or folder path to move")
    destination: str = Field(..., description="Destination directory or target path")
    force: bool = Field(default=False, description="Whether to overwrite existing destination")
    dry_run: bool = Field(default=False, description="Simulate without mutating")


class MoveFileTool(BaseTool):
    """Convenience tool for moving a file or folder."""

    name = "system.move_file"
    description = "Move a file or directory to a destination folder or path (cross-volume safe)"
    risk_level = RiskLevel.MEDIUM
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = MoveFileArgs
    default_timeout_seconds = 10.0

    def __init__(self, service: FileOperationService | None = None) -> None:
        self.service = service or FileOperationService()
        self._parent_tool = FileOperationsTool(service=self.service)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["operation"] = "move"
        return await self._parent_tool.execute(context, args, dry_run=dry_run)


class DeleteFileArgs(BaseModel):
    """Schema for system.delete_file arguments."""

    source: str = Field(..., description="File or empty directory path to delete")
    dry_run: bool = Field(default=False, description="Simulate without mutating")


class DeleteFileTool(BaseTool):
    """Controlled tool for safely deleting a file or empty directory."""

    name = "system.delete_file"
    description = "Safely delete a file or empty directory (High Risk, requires user confirmation)"
    risk_level = RiskLevel.HIGH
    side_effect = SideEffectType.IRREVERSIBLE_SIDE_EFFECT
    args_schema = DeleteFileArgs
    default_timeout_seconds = 10.0

    def __init__(self, service: FileOperationService | None = None) -> None:
        self.service = service or FileOperationService()
        self._parent_tool = FileOperationsTool(service=self.service)

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = dict(arguments)
        args["operation"] = "delete"
        return await self._parent_tool.execute(context, args, dry_run=dry_run)
