"""Structured exception hierarchy and error codes for File & Folder Search."""

from typing import Any

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class SearchErrorCode:
    """Specific error codes for Controlled File and Folder Search."""

    INVALID_SEARCH_QUERY = "INVALID_SEARCH_QUERY"
    INVALID_SEARCH_SCOPE = "INVALID_SEARCH_SCOPE"
    SEARCH_SCOPE_NOT_FOUND = "SEARCH_SCOPE_NOT_FOUND"
    SEARCH_SCOPE_ACCESS_DENIED = "SEARCH_SCOPE_ACCESS_DENIED"
    SEARCH_PROVIDER_UNAVAILABLE = "SEARCH_PROVIDER_UNAVAILABLE"
    SEARCH_TIMEOUT = "SEARCH_TIMEOUT"
    SEARCH_CANCELLED = "SEARCH_CANCELLED"
    SEARCH_VERIFICATION_FAILED = "SEARCH_VERIFICATION_FAILED"
    SEARCH_LIMIT_INVALID = "SEARCH_LIMIT_INVALID"
    PERMISSION_DENIED = "PERMISSION_DENIED"


class SearchError(SystemToolError):
    """Base exception for all search operations."""

    def __init__(
        self,
        message: str,
        error_code: str = SearchErrorCode.INVALID_SEARCH_QUERY,
        retryable: bool = False,
        user_action_required: bool = False,
        tool_name: str = "system.search_files",
        scope: str | None = None,
        query: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=SystemToolErrorCode.OPERATION_FAILED,
            retryable=retryable,
            user_action_required=user_action_required,
            tool_name=tool_name,
        )
        self.search_error_code = error_code
        self.scope = scope
        self.query = query

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        base["error_code"] = self.search_error_code
        if self.scope:
            base["scope"] = self.scope
        if self.query:
            base["query"] = self.query
        return base


class InvalidSearchQueryError(SearchError):
    """Raised when the search query syntax, length, or character content is invalid."""

    def __init__(self, query: str, reason: str = "Query is empty or contains forbidden characters.") -> None:
        super().__init__(
            message=f"Invalid search query '{query}': {reason}",
            error_code=SearchErrorCode.INVALID_SEARCH_QUERY,
            user_action_required=True,
            query=query,
        )


class InvalidSearchScopeError(SearchError):
    """Raised when the search scope contains invalid syntax or traversal patterns."""

    def __init__(self, scope: str, reason: str = "Scope contains invalid syntax or forbidden characters.") -> None:
        super().__init__(
            message=f"Invalid search scope '{scope}': {reason}",
            error_code=SearchErrorCode.INVALID_SEARCH_SCOPE,
            user_action_required=True,
            scope=scope,
        )


class SearchScopeNotFoundError(SearchError):
    """Raised when the requested search directory or drive does not exist on disk."""

    def __init__(self, scope: str, resolved_path: str | None = None) -> None:
        msg = f"Search scope '{scope}' was not found on the local filesystem."
        if resolved_path:
            msg += f" (Resolved path: '{resolved_path}')"
        super().__init__(
            message=msg,
            error_code=SearchErrorCode.SEARCH_SCOPE_NOT_FOUND,
            user_action_required=True,
            scope=scope,
        )


class SearchScopeAccessDeniedError(SearchError):
    """Raised when the search scope exists but cannot be accessed due to permissions."""

    def __init__(self, scope: str, reason: str | None = None) -> None:
        msg = f"Access denied to search scope '{scope}'."
        if reason:
            msg += f" ({reason})"
        super().__init__(
            message=msg,
            error_code=SearchErrorCode.SEARCH_SCOPE_ACCESS_DENIED,
            user_action_required=True,
            scope=scope,
        )


class SearchTimeoutError(SearchError):
    """Raised when the filesystem search exceeds the allotted time boundary."""

    def __init__(self, scope: str, query: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Search for '{query}' in scope '{scope}' timed out after {timeout_seconds:.1f}s.",
            error_code=SearchErrorCode.SEARCH_TIMEOUT,
            retryable=True,
            scope=scope,
            query=query,
        )


class SearchLimitInvalidError(SearchError):
    """Raised when the limit argument is invalid or out of allowed bounds."""

    def __init__(self, limit: Any, reason: str = "Limit must be an integer between 1 and 100.") -> None:
        super().__init__(
            message=f"Invalid search limit '{limit}': {reason}",
            error_code=SearchErrorCode.SEARCH_LIMIT_INVALID,
            user_action_required=True,
        )


class SearchVerificationFailedError(SearchError):
    """Raised when result verification fails post-search."""

    def __init__(self, path: str, reason: str = "Result does not exist on disk or type mismatch.") -> None:
        super().__init__(
            message=f"Verification failed for result '{path}': {reason}",
            error_code=SearchErrorCode.SEARCH_VERIFICATION_FAILED,
            retryable=False,
        )
