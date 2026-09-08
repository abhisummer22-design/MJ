"""Gmail REST API access (Phase 4.3, 4.4, 4.7, 4.9).

Talks to the Gmail v1 REST API over httpx rather than through google-api-python-client:
that client is synchronous, and every other outbound call in this engine is async. A thin
provider also keeps the mapping from Gmail's deeply nested message payload into MJ's flat
`GmailMessage` in one readable place instead of spread across a generated client.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from mj.core.logging import get_logger
from mj.gmail.errors import (
    GmailAuthError,
    GmailInvalidResponseError,
    GmailMessageNotFoundError,
    GmailRateLimitError,
    GmailTimeoutError,
    GmailUnavailableError,
)
from mj.gmail.models import GmailMessage

logger = get_logger("mj.gmail.provider")

API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

MESSAGE_FETCH_CONCURRENCY = 5
"""How many message bodies to fetch at once. Gmail's list call returns only ids, so a
page of 10 means 10 more requests; doing them serially is slow and doing all of them at
once invites rate limiting."""


def _b64url_decode(data: str) -> bytes:
    """Decode Gmail's base64url payloads, which arrive without padding."""
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _header(headers: list[dict[str, Any]], name: str) -> str:
    """Pull one header value out of Gmail's list-of-pairs header format."""
    lowered = name.lower()
    for entry in headers:
        if str(entry.get("name", "")).lower() == lowered:
            return str(entry.get("value", ""))
    return ""


def _walk_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten Gmail's recursive part tree into a single list."""
    parts = [payload]
    for part in payload.get("parts", []) or []:
        parts.extend(_walk_parts(part))
    return parts


def _extract_body_text(payload: dict[str, Any]) -> str:
    """Return the readable text of a message.

    Prefers the text/plain part. Falls back to stripping tags out of text/html, because
    plenty of real mail (newsletters especially) ships HTML only, and returning an empty
    body for those would make summaries silently useless.
    """
    parts = _walk_parts(payload)

    for mime in ("text/plain", "text/html"):
        for part in parts:
            if part.get("mimeType") != mime:
                continue
            data = (part.get("body") or {}).get("data")
            if not data:
                continue
            try:
                text = _b64url_decode(data).decode("utf-8", errors="replace")
            except Exception:
                continue
            if mime == "text/html":
                import re

                text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
                text = re.sub(r"<[^>]+>", " ", text)
                text = re.sub(r"&nbsp;?", " ", text)
                text = re.sub(r"[ \t]+", " ", text)
                text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
            return text.strip()

    return ""


def _has_attachments(payload: dict[str, Any]) -> bool:
    return any(part.get("filename") for part in _walk_parts(payload))


def parse_message(raw: dict[str, Any]) -> GmailMessage:
    """Turn one Gmail API message resource into a flat GmailMessage."""
    payload = raw.get("payload") or {}
    headers = payload.get("headers") or []
    label_ids = list(raw.get("labelIds") or [])

    date: datetime | None = None
    date_header = _header(headers, "Date")
    if date_header:
        try:
            date = parsedate_to_datetime(date_header)
        except (TypeError, ValueError):
            date = None
    if date is None and raw.get("internalDate"):
        # internalDate is epoch milliseconds and is always present, so it is a reliable
        # fallback when a sender writes a Date header that can't be parsed.
        try:
            date = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=UTC)
        except (TypeError, ValueError, OSError):
            date = None

    to_header = _header(headers, "To")
    return GmailMessage(
        id=str(raw.get("id", "")),
        thread_id=str(raw.get("threadId", "")),
        subject=_header(headers, "Subject"),
        sender=_header(headers, "From"),
        recipients=[part.strip() for part in to_header.split(",") if part.strip()],
        date=date,
        snippet=str(raw.get("snippet", "")),
        body_text=_extract_body_text(payload),
        labels=label_ids,
        is_unread="UNREAD" in label_ids,
        has_attachments=_has_attachments(payload),
        # _header already matches case-insensitively, which matters here: senders write
        # this header as both "Message-ID" and "Message-Id".
        message_id_header=_header(headers, "Message-ID"),
    )


def build_mime_message(
    *,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> str:
    """Build a base64url-encoded RFC 5322 message, which is what Gmail's API accepts."""
    message = EmailMessage()
    message["To"] = ", ".join(to)
    message["Subject"] = subject
    if cc:
        message["Cc"] = ", ".join(cc)
    if bcc:
        message["Bcc"] = ", ".join(bcc)
    if in_reply_to:
        # Without these two headers a reply arrives as a new conversation in the
        # recipient's client, even when Gmail files it under the right thread on this end.
        message["In-Reply-To"] = in_reply_to
        message["References"] = references or in_reply_to
    message.set_content(body)
    return _b64url_encode(message.as_bytes())


class GmailProvider:
    """Issues authenticated Gmail API requests and normalizes their failures."""

    def __init__(
        self,
        access_token_provider: Callable[[], Awaitable[str]],
        timeout_seconds: float = 30.0,
    ) -> None:
        self._access_token = access_token_provider
        self.timeout_seconds = timeout_seconds

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = await self._access_token()
        url = f"{API_BASE}{path}"

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.TimeoutException as exc:
            raise GmailTimeoutError(self.timeout_seconds) from exc
        except httpx.HTTPError as exc:
            raise GmailUnavailableError(str(exc)) from exc

        if response.status_code == 401:
            raise GmailAuthError("Google rejected the access token")
        if response.status_code == 403:
            detail = self._error_detail(response)
            # 403 covers both "you used up your quota" and "this account isn't allowed to
            # do that". They need different responses from the user, so keep them apart.
            if "rate" in detail.lower() or "quota" in detail.lower():
                raise GmailRateLimitError()
            raise GmailAuthError(detail or "the account is not permitted to do that")
        if response.status_code == 404:
            raise GmailMessageNotFoundError(path.rsplit("/", 1)[-1])
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            raise GmailRateLimitError(float(retry_after) if retry_after and retry_after.isdigit() else None)
        if response.status_code >= 500:
            raise GmailUnavailableError(f"Gmail returned HTTP {response.status_code}")
        if response.status_code >= 400:
            raise GmailInvalidResponseError(self._error_detail(response) or f"HTTP {response.status_code}")

        if not response.content:
            return {}
        try:
            return response.json()
        except Exception as exc:
            raise GmailInvalidResponseError("response body was not JSON") from exc

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
            error = payload.get("error") or {}
            if isinstance(error, dict):
                return str(error.get("message", ""))
            return str(error)
        except Exception:
            return response.text[:200]

    async def get_profile(self) -> dict[str, Any]:
        """Return the connected account's profile, including its address."""
        return await self._request("GET", "/profile")

    async def list_message_ids(self, query: str, max_results: int) -> list[str]:
        """Return message ids matching a Gmail search query, newest first."""
        payload = await self._request(
            "GET",
            "/messages",
            params={"q": query, "maxResults": max_results},
        )
        messages = payload.get("messages") or []
        return [str(entry["id"]) for entry in messages if entry.get("id")]

    async def get_message(self, message_id: str, *, include_body: bool = True) -> GmailMessage:
        """Fetch and parse one message."""
        payload = await self._request(
            "GET",
            f"/messages/{message_id}",
            # "metadata" skips downloading bodies entirely, which is the difference
            # between listing a mailbox quickly and pulling every newsletter down with it.
            params={"format": "full"} if include_body else {"format": "metadata"},
        )
        return parse_message(payload)

    async def get_messages(self, message_ids: list[str], *, include_body: bool = True) -> list[GmailMessage]:
        """Fetch several messages, bounded so a big page doesn't trip rate limits."""
        semaphore = asyncio.Semaphore(MESSAGE_FETCH_CONCURRENCY)

        async def fetch(message_id: str) -> GmailMessage | None:
            async with semaphore:
                try:
                    return await self.get_message(message_id, include_body=include_body)
                except GmailMessageNotFoundError:
                    # A message deleted between the list call and this one is normal, not
                    # a reason to fail the whole listing.
                    logger.debug("Gmail message %s vanished between list and fetch", message_id)
                    return None

        results = await asyncio.gather(*(fetch(mid) for mid in message_ids))
        return [message for message in results if message is not None]

    async def create_draft(self, raw_message: str, thread_id: str | None = None) -> dict[str, Any]:
        """Create a draft from an encoded MIME message."""
        message: dict[str, Any] = {"raw": raw_message}
        if thread_id:
            message["threadId"] = thread_id
        return await self._request("POST", "/drafts", json_body={"message": message})

    async def get_draft(self, draft_id: str) -> dict[str, Any]:
        """Fetch a draft, including the message it holds."""
        return await self._request("GET", f"/drafts/{draft_id}", params={"format": "full"})

    async def send_draft(self, draft_id: str) -> dict[str, Any]:
        """Send an existing draft exactly as it stands."""
        return await self._request("POST", "/drafts/send", json_body={"id": draft_id})

    async def send_message(self, raw_message: str, thread_id: str | None = None) -> dict[str, Any]:
        """Send an encoded MIME message directly, without creating a draft first."""
        body: dict[str, Any] = {"raw": raw_message}
        if thread_id:
            body["threadId"] = thread_id
        return await self._request("POST", "/messages/send", json_body=body)
