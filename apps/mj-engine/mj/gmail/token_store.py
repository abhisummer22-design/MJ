"""Storage for the Gmail OAuth authorization (Phase 4.2).

The refresh token here is the whole prize: it grants ongoing access to the user's mail
until they revoke it. It is kept in its own file rather than the database or `.env` so
it has exactly one location to protect, to audit, and to delete on disconnect - the same
reasoning behind the separate session-token file.

On the protection itself, honestly: the file is written with owner-only permissions
(0o600), which is a real boundary on Linux and macOS. On Windows, `os.chmod` only
toggles the read-only attribute, so what actually protects it there is the user account's
own profile isolation - any program running as this user can read it, exactly as it could
read the browser's stored cookies. Encrypting it would need a key, and a key stored next
to the ciphertext protects nothing; real at-rest protection needs the OS keystore
(DPAPI on Windows), which is worth doing but is a dependency decision, not a detail to
fake here. What is not deferred: this file never enters logs, never crosses the API, and
`clear()` removes it outright.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from mj.core.logging import get_logger

logger = get_logger("mj.gmail.token_store")

DEFAULT_TOKEN_PATH = Path("data/.gmail_token.json")

EXPIRY_SAFETY_MARGIN_SECONDS = 120
"""Treat a token as expired slightly early. A token that passes the check and then
expires mid-request turns into a confusing auth failure instead of a clean refresh."""


class GmailToken(BaseModel):
    """The stored authorization for one Gmail account."""

    access_token: str = Field(..., description="Short-lived token used on each API call")
    refresh_token: str = Field(..., description="Long-lived token used to mint new access tokens")
    expires_at: datetime = Field(..., description="When the access token stops being accepted")
    scopes: list[str] = Field(default_factory=list, description="Scopes this authorization covers")
    account_email: str = Field(default="", description="Address of the authorized account")
    connected_at: datetime = Field(default_factory=lambda: datetime.now(UTC), description="When it was connected")

    @property
    def is_expired(self) -> bool:
        """Whether the access token needs refreshing before the next call."""
        expires_at = self.expires_at if self.expires_at.tzinfo else self.expires_at.replace(tzinfo=UTC)
        return datetime.now(UTC) >= expires_at - timedelta(seconds=EXPIRY_SAFETY_MARGIN_SECONDS)

    @classmethod
    def from_token_response(
        cls,
        payload: dict,
        *,
        refresh_token: str | None = None,
        account_email: str = "",
        connected_at: datetime | None = None,
    ) -> GmailToken:
        """Build a token from Google's response.

        A refresh response omits `refresh_token` entirely - Google only issues one on the
        first authorization - so the existing one is carried through rather than being
        overwritten with nothing, which would silently disconnect the account on the next
        expiry.
        """
        expires_in = int(payload.get("expires_in", 3600))
        token = payload.get("refresh_token") or refresh_token
        if not token:
            raise ValueError("Token response contained no refresh token and none was carried over.")

        scope = payload.get("scope", "")
        return cls(
            access_token=payload["access_token"],
            refresh_token=token,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
            scopes=scope.split() if isinstance(scope, str) else list(scope or []),
            account_email=account_email,
            connected_at=connected_at or datetime.now(UTC),
        )


class GmailTokenStore:
    """Reads and writes the stored Gmail authorization."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_TOKEN_PATH

    def load(self) -> GmailToken | None:
        """Return the stored token, or None if there isn't a usable one.

        A corrupt or half-written file is treated as "not connected" rather than raising:
        the user can always reconnect, and an unreadable token file must not be able to
        break every Gmail call with a parse error.
        """
        if not self.path.exists():
            return None
        try:
            return GmailToken.model_validate_json(self.path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Stored Gmail token could not be read; treating the account as disconnected", exc_info=True)
            return None

    def save(self, token: GmailToken) -> None:
        """Persist the token with owner-only permissions."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = token.model_dump(mode="json")
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            # Best effort: some filesystems (and Windows) don't implement this. The file
            # is still written - failing the whole connect over a permissions call that
            # was never going to do anything on this platform would be worse.
            logger.debug("Could not set owner-only permissions on the Gmail token file", exc_info=True)

    def clear(self) -> bool:
        """Delete the stored authorization. Returns whether there was one to delete."""
        if not self.path.exists():
            return False
        self.path.unlink()
        return True

    def is_connected(self) -> bool:
        """Whether an account authorization is stored at all."""
        return self.load() is not None


_default_store: GmailTokenStore | None = None


def get_token_store() -> GmailTokenStore:
    """Return the process-wide token store."""
    global _default_store
    if _default_store is None:
        _default_store = GmailTokenStore()
    return _default_store


def reset_token_store() -> None:
    """Drop the cached store so the next call rebuilds it (used by tests)."""
    global _default_store
    _default_store = None
