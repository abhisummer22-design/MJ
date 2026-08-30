"""Domain exceptions for Web Search operations (Phase 2.15)."""

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class WebSearchError(SystemToolError):
    """Base exception for web search operations."""

    def __init__(self, message: str, code: str = "WEB_SEARCH_ERROR") -> None:
        super().__init__(message=message, error_code=SystemToolErrorCode.OPERATION_FAILED)
        self.code = code


class WebSearchInvalidQueryError(WebSearchError):
    """Raised when search query is invalid, empty, or exceeds maximum length."""

    def __init__(self, query: str, reason: str = "Invalid query") -> None:
        super().__init__(
            message=f"Web search query '{query}' is invalid: {reason}",
            code="WEB_SEARCH_INVALID_QUERY",
        )
        self.query = query


class WebSearchTimeoutError(WebSearchError):
    """Raised when search provider request times out."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Web search operation timed out after {timeout_seconds}s.",
            code="WEB_SEARCH_TIMEOUT",
        )
        self.timeout_seconds = timeout_seconds


class WebSearchProviderUnavailableError(WebSearchError):
    """Raised when the search provider is down, unreachable, or returns 503."""

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(
            message=f"Web search provider '{provider}' is unreachable: {reason}",
            code="WEB_SEARCH_PROVIDER_UNAVAILABLE",
        )
        self.provider = provider


class WebSearchAuthError(WebSearchError):
    """Raised when search provider authentication or API key fails."""

    def __init__(self, provider: str = "duckduckgo", reason: str = "Authentication failed") -> None:
        super().__init__(
            message=f"Web search provider '{provider}' authentication failed: {reason}",
            code="WEB_SEARCH_AUTH_FAILED",
        )
        self.provider = provider


class WebSearchRateLimitError(WebSearchError):
    """Raised when search provider rate limits the request (HTTP 429)."""

    def __init__(self, provider: str = "duckduckgo", retry_after: float | None = None) -> None:
        msg = f"Search provider '{provider}' rate limit exceeded."
        if retry_after:
            msg += f" Retry after {retry_after}s."
        super().__init__(message=msg, code="WEB_SEARCH_RATE_LIMITED")
        self.provider = provider
        self.retry_after = retry_after


class WebSearchResultInvalidError(WebSearchError):
    """Raised when search provider returns a malformed or corrupted response payload."""

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(
            message=f"Web search provider '{provider}' returned invalid results payload: {reason}",
            code="WEB_SEARCH_RESULT_INVALID",
        )
        self.provider = provider


class WebSearchCancelledError(WebSearchError):
    """Raised when web search is cancelled in-flight by the user or task manager."""

    def __init__(self, query: str = "") -> None:
        super().__init__(
            message=f"Web search operation was cancelled: '{query}'",
            code="WEB_SEARCH_CANCELLED",
        )


class WebSearchUnsupportedError(WebSearchError):
    """Raised when a search parameter or operation is unsupported by the provider."""

    def __init__(self, feature: str) -> None:
        super().__init__(
            message=f"Web search feature '{feature}' is unsupported.",
            code="WEB_SEARCH_UNSUPPORTED",
        )


class WebSearchSSRFBlockedError(WebSearchError):
    """Raised when a search result URL targets forbidden private/internal network."""

    def __init__(self, url: str, reason: str = "SSRF target blocked") -> None:
        super().__init__(
            message=f"Search result URL '{url}' is blocked: {reason}",
            code="SSRF_TARGET_BLOCKED",
        )
        self.url = url
