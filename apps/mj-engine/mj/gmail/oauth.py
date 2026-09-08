"""Google OAuth 2.0 authorization for Gmail (Phase 4.1).

Uses the loopback-redirect flow that RFC 8252 defines for native apps: MJ opens the
consent page in the user's own browser, Google redirects back to a short-lived local
server, and the authorization code is exchanged for tokens. The alternative - asking the
user to paste credentials into MJ - is exactly the pattern OAuth exists to remove, and
MJ never sees the account password this way.

PKCE is included even though desktop clients also carry a client secret, because that
"secret" ships inside a desktop app and so is not really secret; PKCE is what actually
binds the redirect to the request that started it.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import urllib.parse
from dataclasses import dataclass, field

import httpx

from mj.core.logging import get_logger
from mj.gmail.errors import GmailAuthError, GmailNotConfiguredError, GmailUnavailableError

logger = get_logger("mj.gmail.oauth")

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)
"""The narrowest pair that covers Phase 4: `readonly` for inbox/search/summaries, and
`compose` for drafting and sending. Notably absent is `gmail.modify`, which would also
allow deleting mail - MJ has no feature that needs it, so it is not requested."""

CALLBACK_TIMEOUT_SECONDS = 300.0
"""How long the local callback server waits before giving up. Long enough to pick an
account and read the consent screen, short enough that an abandoned attempt doesn't leave
a listening socket open indefinitely."""

_SUCCESS_PAGE = b"""<!doctype html>
<meta charset="utf-8">
<title>Gmail connected</title>
<body style="font-family: system-ui, sans-serif; background:#0b0f19; color:#e5e7eb;
             display:flex; align-items:center; justify-content:center; height:100vh; margin:0">
  <div style="text-align:center">
    <h1 style="color:#38bdf8; font-size:1.5rem">Gmail connected</h1>
    <p style="color:#94a3b8">You can close this tab and go back to MJ.</p>
  </div>
</body>
"""

_FAILURE_PAGE = b"""<!doctype html>
<meta charset="utf-8">
<title>Gmail not connected</title>
<body style="font-family: system-ui, sans-serif; background:#0b0f19; color:#e5e7eb;
             display:flex; align-items:center; justify-content:center; height:100vh; margin:0">
  <div style="text-align:center">
    <h1 style="color:#f87171; font-size:1.5rem">Gmail was not connected</h1>
    <p style="color:#94a3b8">Close this tab and try again from MJ's settings.</p>
  </div>
</body>
"""


@dataclass
class PendingAuthorization:
    """One in-flight authorization attempt, from opening the browser to the redirect."""

    authorization_url: str
    state: str
    code_verifier: str
    redirect_uri: str
    port: int
    code_future: asyncio.Future[str] = field(repr=False)
    server: asyncio.AbstractServer = field(repr=False)

    async def close(self) -> None:
        """Stop the local callback server, whether or not the code ever arrived."""
        self.server.close()
        try:
            await self.server.wait_closed()
        except Exception:
            logger.debug("Gmail callback server did not close cleanly", exc_info=True)


def _generate_pkce_pair() -> tuple[str, str]:
    """Return a (verifier, challenge) pair for PKCE S256."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


class GmailOAuthFlow:
    """Drives the authorization-code exchange against Google's OAuth endpoints."""

    def __init__(self, client_id: str | None, client_secret: str | None, timeout_seconds: float = 30.0) -> None:
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.timeout_seconds = timeout_seconds

    @property
    def is_configured(self) -> bool:
        """Whether OAuth client credentials are present to authorize with at all."""
        return bool(self.client_id and self.client_secret)

    def _require_configured(self) -> None:
        if not self.is_configured:
            raise GmailNotConfiguredError()

    async def start(self) -> PendingAuthorization:
        """Open a local callback listener and build the consent URL to send the user to.

        The port is chosen by the OS rather than fixed: a hardcoded port fails outright if
        anything else on the machine already holds it. Google permits any loopback port for
        Desktop-app clients precisely so this can be dynamic.
        """
        self._require_configured()

        loop = asyncio.get_running_loop()
        code_future: asyncio.Future[str] = loop.create_future()
        state = secrets.token_urlsafe(32)
        verifier, challenge = _generate_pkce_pair()

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                request_line = await asyncio.wait_for(reader.readline(), timeout=10)
                target = request_line.decode("latin-1").split(" ")[1] if b" " in request_line else "/"
                params = urllib.parse.parse_qs(urllib.parse.urlparse(target).query)

                returned_state = (params.get("state") or [""])[0]
                code = (params.get("code") or [""])[0]
                error = (params.get("error") or [""])[0]

                # The state check is what stops an attacker's redirect from planting their
                # authorization code in this session ("login CSRF") - without it MJ could
                # end up connected to someone else's mailbox.
                ok = bool(code) and not error and secrets.compare_digest(returned_state, state)
                body = _SUCCESS_PAGE if ok else _FAILURE_PAGE
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                    b"Content-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body
                )
                await writer.drain()

                if code_future.done():
                    return
                if ok:
                    code_future.set_result(code)
                else:
                    reason = error or ("state mismatch" if code else "no authorization code was returned")
                    code_future.set_exception(GmailAuthError(reason))
            except Exception as exc:  # the browser hung up, or sent something unparseable
                if not code_future.done():
                    code_future.set_exception(GmailAuthError(str(exc) or "callback failed"))
            finally:
                writer.close()

        server = await asyncio.start_server(handle, host="127.0.0.1", port=0)
        port = server.sockets[0].getsockname()[1]
        redirect_uri = f"http://127.0.0.1:{port}"

        query = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(SCOPES),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                # Google only returns a refresh token when consent is actually shown, and
                # only offline access gets one at all. Without both, MJ would work until
                # the first access token expired an hour later and then silently stop.
                "access_type": "offline",
                "prompt": "consent",
            }
        )

        return PendingAuthorization(
            authorization_url=f"{AUTHORIZATION_ENDPOINT}?{query}",
            state=state,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            port=port,
            code_future=code_future,
            server=server,
        )

    async def wait_for_code(self, pending: PendingAuthorization) -> str:
        """Block until the browser redirect delivers a code, or time out."""
        try:
            return await asyncio.wait_for(pending.code_future, timeout=CALLBACK_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            raise GmailAuthError("the browser never came back with an authorization code") from exc
        finally:
            await pending.close()

    async def exchange_code(self, code: str, pending: PendingAuthorization) -> dict:
        """Trade the authorization code for access and refresh tokens."""
        self._require_configured()
        return await self._token_request(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "code": code,
                "code_verifier": pending.code_verifier,
                "grant_type": "authorization_code",
                "redirect_uri": pending.redirect_uri,
            }
        )

    async def refresh(self, refresh_token: str) -> dict:
        """Mint a fresh access token from the stored refresh token."""
        self._require_configured()
        return await self._token_request(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }
        )

    async def _token_request(self, form: dict[str, str]) -> dict:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(TOKEN_ENDPOINT, data=form)
        except httpx.TimeoutException as exc:
            raise GmailUnavailableError("Google's token endpoint timed out") from exc
        except httpx.HTTPError as exc:
            raise GmailUnavailableError(f"could not reach Google's token endpoint: {exc}") from exc

        if response.status_code >= 400:
            # Google puts the actual cause in the body ("invalid_grant" for a revoked or
            # expired refresh token), which is far more useful than the status code alone.
            detail = ""
            try:
                payload = response.json()
                detail = payload.get("error_description") or payload.get("error") or ""
            except Exception:
                detail = response.text[:200]
            raise GmailAuthError(detail or f"token endpoint returned HTTP {response.status_code}")

        try:
            payload = response.json()
        except Exception as exc:
            raise GmailAuthError("token endpoint returned a non-JSON response") from exc

        if "access_token" not in payload:
            raise GmailAuthError("token endpoint returned no access token")
        return payload
