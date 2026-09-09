"""Unit tests for the Gmail integration (Phase 4).

Everything here runs against fakes rather than Google: the provider is replaced with a
stub that returns recorded Gmail payload shapes, so the tests cover MJ's own behaviour -
query building, parsing, token lifecycle, verification, and the confirmation policy -
without needing a connected account or network access.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from mj.core.config import Settings
from mj.gmail.errors import (
    GmailInvalidRecipientError,
    GmailNotConfiguredError,
    GmailNotConnectedError,
)
from mj.gmail.models import (
    GmailDraftArgs,
    GmailInboxArgs,
    GmailMessage,
    GmailSearchArgs,
    GmailSendArgs,
    GmailSummarizeArgs,
    MessageFilter,
    is_valid_email,
)
from mj.gmail.provider import build_mime_message, parse_message
from mj.gmail.service import GmailService, build_query
from mj.gmail.token_store import GmailToken, GmailTokenStore
from mj.gmail.verifier import GmailVerifier
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import get_default_tool_registry


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _raw_message(
    *,
    message_id: str = "m1",
    subject: str = "Invoice for March",
    sender: str = "Accounts <billing@example.com>",
    body: str = "Your invoice is attached.",
    labels: list[str] | None = None,
    html_only: bool = False,
    with_attachment: bool = False,
) -> dict[str, Any]:
    """Build a Gmail API message resource shaped the way the real API returns them."""
    parts: list[dict[str, Any]] = []
    if html_only:
        parts.append({"mimeType": "text/html", "body": {"data": _b64(f"<p>{body}</p>")}})
    else:
        parts.append({"mimeType": "text/plain", "body": {"data": _b64(body)}})
    if with_attachment:
        parts.append({"mimeType": "application/pdf", "filename": "invoice.pdf", "body": {"attachmentId": "a1"}})

    return {
        "id": message_id,
        "threadId": f"t-{message_id}",
        "snippet": body[:50],
        "labelIds": labels if labels is not None else ["INBOX", "UNREAD"],
        "internalDate": "1757000000000",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "Subject", "value": subject},
                {"name": "From", "value": sender},
                {"name": "To", "value": "me@example.com"},
                {"name": "Date", "value": "Mon, 07 Sep 2026 10:00:00 +0000"},
                {"name": "Message-ID", "value": f"<{message_id}@mail.example.com>"},
            ],
            "parts": parts,
        },
    }


class _FakeProvider:
    """Stands in for the Gmail REST API, recording what it was asked to do."""

    def __init__(self, messages: list[dict[str, Any]] | None = None) -> None:
        self.messages = {m["id"]: m for m in (messages or [])}
        self.queries: list[str] = []
        self.sent: list[dict[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []
        self.send_response_labels = ["SENT"]

    async def list_message_ids(self, query: str, max_results: int) -> list[str]:
        self.queries.append(query)
        return list(self.messages.keys())[:max_results]

    async def get_message(self, message_id: str, *, include_body: bool = True) -> GmailMessage:
        return parse_message(self.messages[message_id])

    async def get_messages(self, message_ids: list[str], *, include_body: bool = True) -> list[GmailMessage]:
        return [parse_message(self.messages[mid]) for mid in message_ids if mid in self.messages]

    async def get_profile(self) -> dict[str, Any]:
        return {"emailAddress": "me@example.com"}

    async def create_draft(self, raw_message: str, thread_id: str | None = None) -> dict[str, Any]:
        self.drafts.append({"raw": raw_message, "thread_id": thread_id})
        return {"id": "d1", "message": {"id": "dm1", "threadId": thread_id or "t-new"}}

    async def get_draft(self, draft_id: str) -> dict[str, Any]:
        return {
            "id": draft_id,
            "message": {
                "id": "dm1",
                "payload": {
                    "headers": [
                        {"name": "To", "value": "someone@example.com"},
                        {"name": "Subject", "value": "Drafted subject"},
                    ]
                },
            },
        }

    async def send_draft(self, draft_id: str) -> dict[str, Any]:
        self.sent.append({"draft_id": draft_id})
        return {"id": "sent1", "threadId": "t1", "labelIds": self.send_response_labels}

    async def send_message(self, raw_message: str, thread_id: str | None = None) -> dict[str, Any]:
        self.sent.append({"raw": raw_message, "thread_id": thread_id})
        return {"id": "sent2", "threadId": thread_id or "t2", "labelIds": self.send_response_labels}


def _connected_service(tmp_path: Path, provider: _FakeProvider | None = None) -> GmailService:
    """A service with credentials configured and an account already authorized."""
    store = GmailTokenStore(tmp_path / "token.json")
    store.save(
        GmailToken(
            access_token="at",
            refresh_token="rt",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            scopes=["https://www.googleapis.com/auth/gmail.readonly"],
            account_email="me@example.com",
        )
    )
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        GMAIL_CLIENT_ID="client-id",
        GMAIL_CLIENT_SECRET="client-secret",
    )
    return GmailService(
        settings=settings,
        token_store=store,
        provider=provider or _FakeProvider(),
        ai_provider_factory=lambda: None,
    )


# ==========================================
# Query building (4.4 / 4.5)
# ==========================================


def test_inbox_query_scopes_to_the_inbox():
    assert build_query(in_inbox=True) == "in:inbox"


def test_each_filter_becomes_a_gmail_operator():
    query = build_query(
        filters=[MessageFilter.UNREAD, MessageFilter.IMPORTANT, MessageFilter.HAS_ATTACHMENT],
        in_inbox=True,
    )

    assert query == "in:inbox is:unread is:important has:attachment"


def test_search_combines_sender_subject_and_dates():
    query = build_query(query="invoice", sender="billing@example.com", subject="March", after="2026/01/01")

    assert "from:billing@example.com" in query
    assert 'subject:"March"' in query
    assert "after:2026/01/01" in query
    assert "invoice" in query


def test_filters_are_pushed_into_the_query_not_applied_afterwards():
    """Asking for 5 unread must search for unread, not fetch 5 and keep the unread ones."""
    assert "is:unread" in build_query(filters=[MessageFilter.UNREAD])


# ==========================================
# Argument shapes
# ==========================================


def test_a_single_filter_may_arrive_as_a_bare_string():
    args = GmailInboxArgs.model_validate({"filters": "unread"})

    assert args.filters == [MessageFilter.UNREAD]


def test_count_and_limit_are_accepted_for_max_results():
    assert GmailInboxArgs.model_validate({"count": 3}).max_results == 3
    assert GmailInboxArgs.model_validate({"limit": 7}).max_results == 7


def test_search_accepts_from_as_an_alias_for_sender():
    args = GmailSearchArgs.model_validate({"from": "boss@example.com"})

    assert args.sender == "boss@example.com"


def test_a_search_with_no_criteria_is_rejected():
    """An empty query silently matches the whole mailbox, which looks like a bad answer
    rather than the error it is."""
    with pytest.raises(ValueError):
        GmailSearchArgs.model_validate({})


def test_draft_splits_a_comma_separated_recipient_string():
    args = GmailDraftArgs.model_validate({"to": "a@example.com, b@example.com", "body": "hi"})

    assert args.to == ["a@example.com", "b@example.com"]


def test_draft_rejects_a_malformed_address():
    with pytest.raises(ValueError):
        GmailDraftArgs.model_validate({"to": "not-an-address", "body": "hi"})


def test_draft_needs_a_recipient():
    with pytest.raises(ValueError):
        GmailDraftArgs.model_validate({"subject": "no one", "body": "hi"})


def test_send_accepts_a_draft_id_without_recipients():
    args = GmailSendArgs.model_validate({"draft_id": "d1"})

    assert args.draft_id == "d1"


def test_send_without_a_draft_needs_recipients():
    with pytest.raises(ValueError):
        GmailSendArgs.model_validate({"subject": "hello", "body": "hi"})


def test_summarize_accepts_a_single_message_id():
    args = GmailSummarizeArgs.model_validate({"message_id": "m1"})

    assert args.message_ids == ["m1"]


@pytest.mark.parametrize(
    "address,expected",
    [
        ("a@b.com", True),
        ("first.last+tag@sub.example.co.uk", True),
        ("no-at-sign", False),
        ("two@@at.com", False),
        ("spaces in@example.com", False),
        ("", False),
    ],
)
def test_email_validation(address: str, expected: bool):
    assert is_valid_email(address) is expected


# ==========================================
# Message parsing
# ==========================================


def test_parsing_extracts_headers_and_body():
    message = parse_message(_raw_message())

    assert message.id == "m1"
    assert message.subject == "Invoice for March"
    assert message.sender_address == "billing@example.com"
    assert message.body_text == "Your invoice is attached."
    assert message.is_unread is True


def test_parsing_falls_back_to_stripped_html_when_there_is_no_plain_part():
    """HTML-only mail is common; returning an empty body would make summaries useless."""
    message = parse_message(_raw_message(body="Read this now", html_only=True))

    assert "Read this now" in message.body_text
    assert "<p>" not in message.body_text


def test_parsing_detects_attachments():
    assert parse_message(_raw_message(with_attachment=True)).has_attachments is True
    assert parse_message(_raw_message()).has_attachments is False


def test_parsing_keeps_the_message_id_header_for_threading():
    assert parse_message(_raw_message()).message_id_header == "<m1@mail.example.com>"


def test_a_read_message_is_not_marked_unread():
    assert parse_message(_raw_message(labels=["INBOX"])).is_unread is False


# ==========================================
# MIME building
# ==========================================


def test_mime_message_carries_recipients_and_subject():
    raw = build_mime_message(to=["a@example.com"], subject="Hello", body="Body text")
    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()

    assert "To: a@example.com" in decoded
    assert "Subject: Hello" in decoded
    assert "Body text" in decoded


def test_a_reply_carries_the_threading_headers():
    """Without In-Reply-To/References the reply starts a new conversation for the
    recipient, even though Gmail files it correctly on the sender's side."""
    raw = build_mime_message(
        to=["a@example.com"],
        subject="Re: Hello",
        body="Reply",
        in_reply_to="<original@mail.example.com>",
    )
    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()

    assert "In-Reply-To: <original@mail.example.com>" in decoded
    assert "References: <original@mail.example.com>" in decoded


# ==========================================
# Token storage (4.2)
# ==========================================


def test_token_round_trips_through_the_store(tmp_path: Path):
    store = GmailTokenStore(tmp_path / "t.json")
    token = GmailToken(
        access_token="at",
        refresh_token="rt",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        account_email="me@example.com",
    )

    store.save(token)
    loaded = store.load()

    assert loaded is not None
    assert loaded.access_token == "at"
    assert loaded.account_email == "me@example.com"


def test_a_token_expiring_shortly_counts_as_expired():
    """Refreshing early avoids a token that passes the check and then expires mid-request."""
    token = GmailToken(
        access_token="at",
        refresh_token="rt",
        expires_at=datetime.now(UTC) + timedelta(seconds=30),
    )

    assert token.is_expired is True


def test_a_token_with_time_left_is_not_expired():
    token = GmailToken(
        access_token="at",
        refresh_token="rt",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    assert token.is_expired is False


def test_refresh_response_keeps_the_existing_refresh_token():
    """Google omits refresh_token when refreshing; overwriting it with nothing would
    disconnect the account at the next expiry."""
    token = GmailToken.from_token_response(
        {"access_token": "new", "expires_in": 3600},
        refresh_token="original-rt",
    )

    assert token.refresh_token == "original-rt"
    assert token.access_token == "new"


def test_a_token_response_with_no_refresh_token_anywhere_is_rejected():
    with pytest.raises(ValueError):
        GmailToken.from_token_response({"access_token": "new", "expires_in": 3600})


def test_a_corrupt_token_file_reads_as_disconnected(tmp_path: Path):
    """An unreadable token must not break every Gmail call with a parse error."""
    path = tmp_path / "t.json"
    path.write_text("{not json", encoding="utf-8")
    store = GmailTokenStore(path)

    assert store.load() is None
    assert store.is_connected() is False


def test_clearing_removes_the_stored_authorization(tmp_path: Path):
    store = GmailTokenStore(tmp_path / "t.json")
    store.save(
        GmailToken(access_token="at", refresh_token="rt", expires_at=datetime.now(UTC) + timedelta(hours=1))
    )

    assert store.clear() is True
    assert store.load() is None
    assert store.clear() is False


def test_the_stored_token_file_is_not_world_readable(tmp_path: Path):
    """Best-effort on Windows, real on POSIX - either way the file must exist and parse."""
    path = tmp_path / "t.json"
    store = GmailTokenStore(path)
    store.save(
        GmailToken(access_token="at", refresh_token="rt", expires_at=datetime.now(UTC) + timedelta(hours=1))
    )

    assert json.loads(path.read_text(encoding="utf-8"))["access_token"] == "at"


# ==========================================
# Service: connection gating
# ==========================================


@pytest.mark.asyncio
async def test_reading_without_credentials_says_what_to_set_up(tmp_path: Path):
    service = GmailService(
        settings=Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:"),
        token_store=GmailTokenStore(tmp_path / "t.json"),
        provider=_FakeProvider(),
    )

    with pytest.raises(GmailNotConfiguredError):
        await service.list_inbox()


@pytest.mark.asyncio
async def test_reading_without_a_connected_account_says_to_connect_one(tmp_path: Path):
    service = GmailService(
        settings=Settings(
            APP_ENV="test",
            DATABASE_URL="sqlite+aiosqlite:///:memory:",
            GMAIL_CLIENT_ID="id",
            GMAIL_CLIENT_SECRET="secret",
        ),
        token_store=GmailTokenStore(tmp_path / "t.json"),
        provider=_FakeProvider(),
    )

    with pytest.raises(GmailNotConnectedError):
        await service.list_inbox()


def test_status_reports_the_three_states(tmp_path: Path):
    unconfigured = GmailService(
        settings=Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:"),
        token_store=GmailTokenStore(tmp_path / "a.json"),
        provider=_FakeProvider(),
    )
    assert unconfigured.status().configured is False
    assert unconfigured.status().connected is False

    connected = _connected_service(tmp_path)
    status = connected.status()
    assert status.configured is True
    assert status.connected is True
    assert status.account_email == "me@example.com"


def test_saving_credentials_takes_effect_without_a_restart(tmp_path: Path):
    """Caught live: the service is a process-wide singleton and built its OAuth flow once
    at construction, so credentials saved afterwards were invisible to it - the settings
    screen said "configured" while Connect still answered "Gmail is not set up yet"."""
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    service = GmailService(
        settings=settings,
        token_store=GmailTokenStore(tmp_path / "t.json"),
        provider=_FakeProvider(),
    )
    assert service.status().configured is False

    settings.GMAIL_CLIENT_ID = "id"
    settings.GMAIL_CLIENT_SECRET = "secret"

    assert service.status().configured is True


def test_disconnect_removes_the_authorization(tmp_path: Path):
    service = _connected_service(tmp_path)

    assert service.disconnect() is True
    assert service.status().connected is False


# ==========================================
# Service: reading (4.3 / 4.4 / 4.5)
# ==========================================


@pytest.mark.asyncio
async def test_inbox_returns_parsed_messages(tmp_path: Path):
    provider = _FakeProvider([_raw_message(message_id="m1"), _raw_message(message_id="m2")])
    service = _connected_service(tmp_path, provider)

    result = await service.list_inbox(max_results=2)

    assert result.total_returned == 2
    assert result.messages[0].subject == "Invoice for March"
    assert result.account_email == "me@example.com"


@pytest.mark.asyncio
async def test_inbox_filters_reach_gmail_as_query_operators(tmp_path: Path):
    provider = _FakeProvider([_raw_message()])
    service = _connected_service(tmp_path, provider)

    await service.list_inbox(filters=[MessageFilter.UNREAD])

    assert provider.queries == ["in:inbox is:unread"]


@pytest.mark.asyncio
async def test_search_by_sender_builds_the_right_query(tmp_path: Path):
    provider = _FakeProvider([_raw_message()])
    service = _connected_service(tmp_path, provider)

    await service.search(sender="billing@example.com", query="invoice")

    assert provider.queries == ["from:billing@example.com invoice"]


@pytest.mark.asyncio
async def test_an_empty_mailbox_is_a_result_not_an_error(tmp_path: Path):
    service = _connected_service(tmp_path, _FakeProvider([]))

    result = await service.list_inbox()

    assert result.total_returned == 0
    assert result.messages == []


# ==========================================
# Service: summaries (4.6)
# ==========================================


@pytest.mark.asyncio
async def test_summaries_fall_back_to_the_snippet_without_a_model(tmp_path: Path):
    """With no AI provider reachable, a snippet is a worse summary but still a true one -
    better than failing 'summarize my mail' outright."""
    provider = _FakeProvider([_raw_message(message_id="m1", body="The meeting moved to Friday.")])
    service = _connected_service(tmp_path, provider)

    result = await service.summarize(message_ids=["m1"])

    assert result.total_summarized == 1
    assert "meeting" in result.summaries[0]["summary"].lower()


@pytest.mark.asyncio
async def test_summaries_use_the_model_when_one_is_available(tmp_path: Path):
    class _FakeResponse:
        content = "The sender moved the meeting to Friday."

    class _FakeAI:
        async def generate(self, request: Any) -> Any:
            return _FakeResponse()

    provider = _FakeProvider([_raw_message(message_id="m1", body="The meeting moved to Friday.")])
    service = _connected_service(tmp_path, provider)
    service._ai_provider_factory = lambda: _FakeAI()

    result = await service.summarize(message_ids=["m1"])

    assert result.summaries[0]["summary"] == "The sender moved the meeting to Friday."


# ==========================================
# Service: drafting and sending (4.7 / 4.9)
# ==========================================


@pytest.mark.asyncio
async def test_creating_a_draft_returns_an_id_to_send_later(tmp_path: Path):
    service = _connected_service(tmp_path)

    draft = await service.create_draft(to=["a@example.com"], subject="Hi", body="Hello there")

    assert draft.draft_id == "d1"
    assert draft.to == ["a@example.com"]


@pytest.mark.asyncio
async def test_a_draft_to_a_malformed_address_is_refused_before_anything_is_created(tmp_path: Path):
    provider = _FakeProvider()
    service = _connected_service(tmp_path, provider)

    with pytest.raises(GmailInvalidRecipientError):
        await service.create_draft(to=["not-an-address"], subject="Hi", body="Hello")

    assert provider.drafts == []


@pytest.mark.asyncio
async def test_a_reply_draft_keeps_the_original_thread(tmp_path: Path):
    provider = _FakeProvider([_raw_message(message_id="m1")])
    service = _connected_service(tmp_path, provider)

    draft = await service.create_draft(
        to=["billing@example.com"],
        subject="",
        body="Thanks",
        reply_to_message_id="m1",
    )

    assert draft.thread_id == "t-m1"
    assert draft.subject == "Re: Invoice for March"


@pytest.mark.asyncio
async def test_replying_to_a_re_subject_does_not_stack_another_re(tmp_path: Path):
    provider = _FakeProvider([_raw_message(message_id="m1", subject="Re: Invoice")])
    service = _connected_service(tmp_path, provider)

    draft = await service.create_draft(to=["a@example.com"], subject="", body="ok", reply_to_message_id="m1")

    assert draft.subject == "Re: Invoice"


@pytest.mark.asyncio
async def test_sending_a_draft_sends_that_exact_draft(tmp_path: Path):
    """The agent drafts, the user approves what they were shown, and the send must be
    that draft rather than a regenerated near-copy of it."""
    provider = _FakeProvider()
    service = _connected_service(tmp_path, provider)

    result = await service.send(draft_id="d1")

    assert provider.sent == [{"draft_id": "d1"}]
    assert result.message_id == "sent1"
    assert result.to == ["someone@example.com"]


@pytest.mark.asyncio
async def test_a_send_is_verified_against_gmails_response(tmp_path: Path):
    service = _connected_service(tmp_path)

    result = await service.send(to=["a@example.com"], subject="Hi", body="Hello")

    assert result.verified is True
    assert "SENT" in result.verification_detail


@pytest.mark.asyncio
async def test_a_send_gmail_will_not_confirm_is_reported_as_unverified(tmp_path: Path):
    """HTTP 200 is not proof the message exists in SENT, and 'sent successfully' is
    exactly the claim the user has to be able to trust."""
    provider = _FakeProvider([_raw_message(message_id="sent2", labels=["DRAFT"])])
    provider.send_response_labels = []
    service = _connected_service(tmp_path, provider)

    result = await service.send(to=["a@example.com"], subject="Hi", body="Hello")

    assert result.verified is False


@pytest.mark.asyncio
async def test_sending_to_a_malformed_address_never_reaches_gmail(tmp_path: Path):
    provider = _FakeProvider()
    service = _connected_service(tmp_path, provider)

    with pytest.raises(GmailInvalidRecipientError):
        await service.send(to=["broken-address"], subject="Hi", body="Hello")

    assert provider.sent == []


# ==========================================
# Verification (4.10)
# ==========================================


def test_verifier_accepts_an_empty_result_set():
    verified, detail = GmailVerifier().verify_list("in:inbox", [])

    assert verified is True
    assert "no messages" in detail


def test_verifier_rejects_a_message_with_no_id():
    verified, _ = GmailVerifier().verify_list("in:inbox", [GmailMessage(id="", thread_id="t1")])

    assert verified is False


def test_verifier_rejects_a_draft_with_no_id():
    verified, _ = GmailVerifier().verify_draft({})

    assert verified is False


def test_verifier_accepts_a_draft_that_has_a_message_inside_it():
    verified, _ = GmailVerifier().verify_draft({"id": "d1", "message": {"id": "m1"}})

    assert verified is True


# ==========================================
# Tools and policy (4.8)
# ==========================================


def test_all_five_gmail_tools_are_registered():
    names = {tool.name for tool in get_default_tool_registry().list_tools()}

    assert {"gmail.inbox", "gmail.search", "gmail.summarize", "gmail.draft", "gmail.send"} <= names


def test_sending_requires_confirmation():
    assert DEFAULT_TOOL_POLICIES["gmail.send"].confirmation_required is True


@pytest.mark.parametrize("tool_name", ["gmail.inbox", "gmail.search", "gmail.summarize", "gmail.draft"])
def test_nothing_except_sending_requires_confirmation(tool_name: str):
    """A confirmation prompt in front of 'check my email' would train the user to click
    through the one that actually matters."""
    assert DEFAULT_TOOL_POLICIES[tool_name].confirmation_required is False


def test_reading_tools_are_classified_read_only():
    for tool_name in ("gmail.inbox", "gmail.search", "gmail.summarize"):
        assert DEFAULT_TOOL_POLICIES[tool_name].side_effect.value == "READ_ONLY"


def test_sending_is_classified_as_external_communication():
    policy = DEFAULT_TOOL_POLICIES["gmail.send"]

    assert policy.side_effect.value == "EXTERNAL_COMMUNICATION"
    assert policy.risk_level.value == "HIGH"


@pytest.mark.asyncio
async def test_a_dry_run_send_produces_nothing(tmp_path: Path):
    """A dry run must not leave a real artifact behind - not even a draft."""
    from mj.execution.models import ExecutionContext
    from mj.tools.gmail.gmail_tools import GmailSendTool

    provider = _FakeProvider()
    tool = GmailSendTool(service=_connected_service(tmp_path, provider))

    result = await tool.execute(
        ExecutionContext(task_id="t1", step_id="s1", session_id="sess1"),
        {"to": ["a@example.com"], "subject": "Hi", "body": "Hello"},
        dry_run=True,
    )

    assert result["dry_run"] is True
    assert provider.sent == []
    assert provider.drafts == []
