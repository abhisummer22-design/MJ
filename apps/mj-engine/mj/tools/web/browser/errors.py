"""Exception classes for Browser Automation and Browser Session Manager (Phase 2.16)."""

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class BrowserError(SystemToolError):
    """Base exception for all browser operations."""

    def __init__(self, message: str, code: str = "BROWSER_ERROR") -> None:
        super().__init__(message=message, error_code=SystemToolErrorCode.OPERATION_FAILED)
        self.code = code


class BrowserStartError(BrowserError):
    """Raised when browser process startup fails."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Browser startup failed: {reason}",
            code="BROWSER_START_FAILED",
        )
        self.reason = reason


class BrowserUnavailableError(BrowserError):
    """Raised when Playwright browser engine cannot be initialized or launched."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Playwright browser engine is unavailable: {reason}",
            code="BROWSER_UNAVAILABLE",
        )
        self.reason = reason


class BrowserContextError(BrowserError):
    """Raised when creating or configuring a browser context fails."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Browser context creation failed: {reason}",
            code="BROWSER_CONTEXT_FAILED",
        )
        self.reason = reason


class BrowserSessionClosedError(BrowserError):
    """Raised when an operation targets a closed or non-existent session."""

    def __init__(self, session_id: str) -> None:
        super().__init__(
            message=f"Browser session '{session_id}' is closed or terminated.",
            code="BROWSER_SESSION_CLOSED",
        )
        self.session_id = session_id


class BrowserSessionNotFoundError(BrowserError):
    """Raised when a requested session is not found in the session registry."""

    def __init__(self, session_id: str) -> None:
        super().__init__(
            message=f"Browser session '{session_id}' was not found.",
            code="BROWSER_SESSION_NOT_FOUND",
        )
        self.session_id = session_id


class BrowserSessionStaleError(BrowserError):
    """Raised when a browser session is in a degraded or unrecoverable state."""

    def __init__(self, session_id: str, reason: str) -> None:
        super().__init__(
            message=f"Browser session '{session_id}' is stale: {reason}",
            code="BROWSER_SESSION_STALE",
        )
        self.session_id = session_id
        self.reason = reason


class BrowserNoActivePageError(BrowserError):
    """Raised when no active page exists in the browser session."""

    def __init__(self, session_id: str) -> None:
        super().__init__(
            message=f"No active page available in browser session '{session_id}'.",
            code="BROWSER_NO_ACTIVE_PAGE",
        )
        self.session_id = session_id


class BrowserPageClosedError(BrowserError):
    """Raised when a page was unexpectedly closed."""

    def __init__(self, tab_id: str | None = None) -> None:
        target = f"tab '{tab_id}'" if tab_id else "active page"
        super().__init__(
            message=f"Browser page for {target} has been closed.",
            code="BROWSER_PAGE_CLOSED",
        )
        self.tab_id = tab_id


class BrowserTabNotFoundError(BrowserError):
    """Raised when a specific tab ID does not exist in the session."""

    def __init__(self, tab_id: str, session_id: str) -> None:
        super().__init__(
            message=f"Tab '{tab_id}' was not found in browser session '{session_id}'.",
            code="BROWSER_TAB_NOT_FOUND",
        )
        self.tab_id = tab_id
        self.session_id = session_id


class BrowserTimeoutError(BrowserError):
    """Raised when a browser startup, connection, or lifecycle operation times out."""

    def __init__(self, operation: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Browser operation '{operation}' timed out after {timeout_seconds}s.",
            code="BROWSER_TIMEOUT",
        )
        self.operation = operation
        self.timeout_seconds = timeout_seconds


class BrowserSecurityError(BrowserError):
    """Raised when an action violates browser safety policies (SSRF, forbidden scheme, local access)."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Browser security violation: {reason}",
            code="BROWSER_SECURITY_VIOLATION",
        )
        self.reason = reason


class BrowserNavigationError(BrowserError):
    """Raised when page navigation fails or returns error status."""

    def __init__(self, url: str, reason: str) -> None:
        super().__init__(
            message=f"Failed to navigate to '{url}': {reason}",
            code="BROWSER_NAVIGATION_FAILED",
        )
        self.url = url
        self.reason = reason


class BrowserElementNotFoundError(BrowserError):
    """Raised when target selector or element is not found on page."""

    def __init__(self, selector: str) -> None:
        super().__init__(
            message=f"Element matching selector '{selector}' was not found on page.",
            code="BROWSER_ELEMENT_NOT_FOUND",
        )
        self.selector = selector


class BrowserActionTimeoutError(BrowserError):
    """Raised when a browser action exceeds bounded timeout."""

    def __init__(self, action: str, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Browser action '{action}' timed out after {timeout_seconds}s.",
            code="BROWSER_TIMEOUT",
        )
        self.action = action
        self.timeout_seconds = timeout_seconds


class BrowserElementNotActionableError(BrowserError):
    """Raised when an element exists in DOM but cannot be clicked or typed into."""

    def __init__(self, selector: str, reason: str = "Element is not visible, disabled, or obstructed") -> None:
        super().__init__(
            message=f"Element '{selector}' is not actionable: {reason}",
            code="BROWSER_ELEMENT_NOT_ACTIONABLE",
        )
        self.selector = selector
        self.reason = reason


class BrowserTypeFailedError(BrowserError):
    """Raised when typing text into an input element fails."""

    def __init__(self, selector: str, reason: str) -> None:
        super().__init__(
            message=f"Failed to type into element '{selector}': {reason}",
            code="BROWSER_TYPE_FAILED",
        )
        self.selector = selector
        self.reason = reason


class BrowserClickFailedError(BrowserError):
    """Raised when clicking an element fails."""

    def __init__(self, selector: str, reason: str) -> None:
        super().__init__(
            message=f"Failed to click element '{selector}': {reason}",
            code="BROWSER_CLICK_FAILED",
        )
        self.selector = selector
        self.reason = reason


class BrowserScrollFailedError(BrowserError):
    """Raised when scrolling webpage fails."""

    def __init__(self, direction: str, reason: str) -> None:
        super().__init__(
            message=f"Failed to scroll {direction}: {reason}",
            code="BROWSER_SCROLL_FAILED",
        )
        self.direction = direction
        self.reason = reason


class BrowserHistoryFailedError(BrowserError):
    """Raised when back or forward history navigation fails."""

    def __init__(self, action: str, reason: str) -> None:
        super().__init__(
            message=f"Browser history navigation '{action}' failed: {reason}",
            code="BROWSER_HISTORY_FAILED",
        )
        self.action = action
        self.reason = reason


class BrowserActionCancelledError(BrowserError):
    """Raised when a running browser operation is aborted or cancelled."""

    def __init__(self, action: str) -> None:
        super().__init__(
            message=f"Browser action '{action}' was cancelled.",
            code="BROWSER_ACTION_CANCELLED",
        )
        self.action = action


class BrowserVerificationFailedError(BrowserError):
    """Raised when verification of browser action outcome fails."""

    def __init__(self, action: str, expected: str, actual: str, reason: str) -> None:
        super().__init__(
            message=f"Browser verification failed for '{action}': expected '{expected}', got '{actual}'. ({reason})",
            code="BROWSER_VERIFICATION_FAILED",
        )
        self.action = action
        self.expected = expected
        self.actual = actual
        self.reason = reason


class BrowserPolicyDeniedError(BrowserError):
    """Raised when a browser action is rejected by safety or permission policy."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Browser action denied by policy: {reason}",
            code="BROWSER_POLICY_DENIED",
        )
        self.reason = reason
