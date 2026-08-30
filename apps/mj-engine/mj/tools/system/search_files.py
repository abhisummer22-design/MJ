"""Controlled SearchFilesTool implementation consuming Phase 2.6 search subsystem."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.errors import ToolArgumentInvalidError, ToolExecutionFailedError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.search.errors import (
    InvalidSearchQueryError,
    InvalidSearchScopeError,
    SearchError,
    SearchLimitInvalidError,
    SearchScopeAccessDeniedError,
    SearchScopeNotFoundError,
    SearchTimeoutError,
)
from mj.tools.system.search.models import SearchFilesArgs
from mj.tools.system.search.service import FileSearchService


class SearchFilesTool(BaseTool):
    """Safely searches for files and folders on the Windows filesystem with bounded scope and ranking."""

    name = "system.search_files"
    description = "Search for files and folders in a controlled location with name matching, extension filter, and ranking"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY
    args_schema = SearchFilesArgs
    default_timeout_seconds = 15.0

    def __init__(self, service: FileSearchService | None = None) -> None:
        self.service = service or FileSearchService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate search arguments, execute bounded search, and return structured result."""
        raw_query = arguments.get("query")
        if not raw_query or not str(raw_query).strip():
            raise ToolArgumentInvalidError(self.name, "Search query must be provided and non-empty.")

        query = str(raw_query).strip()
        scope = arguments.get("scope") or "Downloads"
        file_type = arguments.get("file_type") or "both"
        extension = arguments.get("extension")
        limit = int(arguments.get("limit", 20))
        created_after = arguments.get("created_after")
        created_before = arguments.get("created_before")
        modified_after = arguments.get("modified_after")
        modified_before = arguments.get("modified_before")

        try:
            payload = await self.service.search(
                query=query,
                scope=scope,
                file_type=file_type,
                extension=extension,
                limit=limit,
                created_after=created_after,
                created_before=created_before,
                modified_after=modified_after,
                modified_before=modified_before,
                timeout_seconds=self.default_timeout_seconds,
                dry_run=dry_run,
            )
            return payload.model_dump()

        except (
            InvalidSearchQueryError,
            InvalidSearchScopeError,
            SearchScopeNotFoundError,
            SearchScopeAccessDeniedError,
            SearchLimitInvalidError,
        ) as err:
            raise ToolArgumentInvalidError(self.name, err.message) from err
        except SearchTimeoutError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except SearchError as err:
            raise ToolExecutionFailedError(self.name, err.message) from err
        except Exception as err:
            raise ToolExecutionFailedError(self.name, f"Unexpected error searching files: {err}") from err


class FindFilesTool(SearchFilesTool):
    """Alias tool for searching files directly."""

    name = "system.find_files"
    description = "Alias for system.search_files to locate files and folders"
