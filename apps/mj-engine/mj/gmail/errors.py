"""Domain exceptions for Gmail operations (Phase 4)."""

from mj.tools.system.errors import SystemToolError, SystemToolErrorCode


class GmailError(SystemToolError):
    """Base exception for Gmail operations."""

    def __init__(self, message: str, code: str = "GMAIL_ERROR") -> None:
        super().__init__(message=message, error_code=SystemToolErrorCode.OPERATION_FAILED)
        self.code = code


class GmailNotConfiguredError(GmailError):
    """Raised when no Google OAuth client credentials have been provided.

    This is the one failure the user has to fix outside MJ: Google issues OAuth client
    credentials per project, and there is no way for MJ to create them on their behalf.
    """

    def __init__(self) -> None:
        super().__init__(
            message=(
                "Gmail is not set up yet. Create an OAuth client (type: Desktop app) in the "
                "Google Cloud console with the Gmail API enabled, then add its client ID and "
                "secret in Settings."
            ),
            code="GMAIL_NOT_CONFIGURED",
        )


class GmailNotConnectedError(GmailError):
    """Raised when credentials exist but no account has been authorized yet."""

    def __init__(self) -> None:
        super().__init__(
            message="No Gmail account is connected. Connect one from Settings first.",
            code="GMAIL_NOT_CONNECTED",
        )


class GmailAuthError(GmailError):
    """Raised when Google rejects the stored authorization.

    Distinct from GmailNotConnectedError: something *was* connected, and Google has since
    refused it - the refresh token was revoked, expired after inactivity, or the account
    password changed. The only fix is reconnecting, so say that rather than retrying.
    """

    def __init__(self, reason: str = "Authorization was rejected") -> None:
        super().__init__(
            message=f"Gmail authorization failed: {reason}. Reconnect the account from Settings.",
            code="GMAIL_AUTH_FAILED",
        )
        self.reason = reason


class GmailTimeoutError(GmailError):
    """Raised when a Gmail API request times out."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Gmail request timed out after {timeout_seconds}s.",
            code="GMAIL_TIMEOUT",
        )
        self.timeout_seconds = timeout_seconds


class GmailUnavailableError(GmailError):
    """Raised when the Gmail API is unreachable or returns a server-side failure."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Gmail is unreachable: {reason}",
            code="GMAIL_UNAVAILABLE",
        )
        self.reason = reason


class GmailRateLimitError(GmailError):
    """Raised when Google rate limits the request (HTTP 429 or quota exceeded)."""

    def __init__(self, retry_after: float | None = None) -> None:
        message = "Gmail rate limit exceeded."
        if retry_after:
            message += f" Retry after {retry_after}s."
        super().__init__(message=message, code="GMAIL_RATE_LIMITED")
        self.retry_after = retry_after


class GmailMessageNotFoundError(GmailError):
    """Raised when a referenced message or draft no longer exists."""

    def __init__(self, message_id: str) -> None:
        super().__init__(
            message=f"Gmail message '{message_id}' was not found. It may have been deleted or moved.",
            code="GMAIL_MESSAGE_NOT_FOUND",
        )
        self.message_id = message_id


class GmailInvalidResponseError(GmailError):
    """Raised when Gmail returns a payload that does not match what the API documents."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Gmail returned an unusable response: {reason}",
            code="GMAIL_INVALID_RESPONSE",
        )
        self.reason = reason


class GmailInvalidRecipientError(GmailError):
    """Raised before anything is sent, when a recipient address is not a valid address.

    Deliberately a hard failure rather than a best-effort send: a malformed address is
    the difference between mail reaching the intended person and reaching someone else.
    """

    def __init__(self, recipient: str) -> None:
        super().__init__(
            message=f"'{recipient}' is not a valid email address.",
            code="GMAIL_INVALID_RECIPIENT",
        )
        self.recipient = recipient
