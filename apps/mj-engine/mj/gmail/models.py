"""Gmail domain models: messages, filters, and tool arguments (Phase 4)."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

MAX_RESULTS_LIMIT = 50
"""Hard ceiling on how many messages one call may return. Gmail itself allows far more,
but every returned message is fetched individually to get its headers and body, so a
large number turns one request into a slow burst of them."""

DEFAULT_MAX_RESULTS = 10

_EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def is_valid_email(address: str) -> bool:
    """Check an address is well-formed enough to send to.

    Deliberately not a full RFC 5322 implementation - that accepts forms no real mail
    client produces. This rejects the mistakes that actually happen: empty strings,
    missing @, spaces, and multiple addresses crammed into one field.
    """
    return bool(_EMAIL_RE.match(address.strip()))


class MessageFilter(str, Enum):
    """Filters MJ can apply when listing mail (Phase 4.5).

    Each maps to a Gmail search operator rather than post-filtering locally, so the
    "10 messages" the user asked for are 10 matching messages, not 10 fetched and then
    thinned to 3.
    """

    UNREAD = "unread"
    IMPORTANT = "important"
    STARRED = "starred"
    HAS_ATTACHMENT = "has_attachment"


FILTER_QUERY_FRAGMENTS: dict[MessageFilter, str] = {
    MessageFilter.UNREAD: "is:unread",
    MessageFilter.IMPORTANT: "is:important",
    MessageFilter.STARRED: "is:starred",
    MessageFilter.HAS_ATTACHMENT: "has:attachment",
}


class GmailMessage(BaseModel):
    """One message, flattened from Gmail's nested payload into what a reply needs."""

    id: str = Field(..., description="Gmail message identifier")
    thread_id: str = Field(..., description="Identifier of the thread this message belongs to")
    subject: str = Field(default="", description="Subject line, empty if the message has none")
    sender: str = Field(default="", description="Raw From header, e.g. 'Name <a@b.com>'")
    recipients: list[str] = Field(default_factory=list, description="Raw To header addresses")
    date: datetime | None = Field(default=None, description="When Gmail received the message")
    snippet: str = Field(default="", description="Short preview Gmail generates for the message")
    body_text: str = Field(default="", description="Plain-text body, decoded and stripped of HTML")
    labels: list[str] = Field(default_factory=list, description="Gmail label IDs on the message")
    is_unread: bool = Field(default=False, description="Whether the UNREAD label is present")
    has_attachments: bool = Field(default=False, description="Whether any part is an attachment")
    message_id_header: str = Field(
        default="",
        description=(
            "The RFC 5322 Message-ID header. Needed to build In-Reply-To/References when "
            "replying, which is what makes the reply thread in the recipient's mail client "
            "rather than arriving as a new conversation."
        ),
    )

    @property
    def sender_address(self) -> str:
        """Return just the address from the From header, without the display name."""
        match = re.search(r"<([^>]+)>", self.sender)
        return match.group(1).strip() if match else self.sender.strip()


class GmailListResult(BaseModel):
    """Result of listing or searching mail."""

    messages: list[GmailMessage] = Field(default_factory=list, description="Matching messages, newest first")
    total_returned: int = Field(default=0, description="How many messages this call returned")
    query: str = Field(default="", description="Gmail search query that produced these results")
    account_email: str = Field(default="", description="Address of the connected account")


class GmailSummaryResult(BaseModel):
    """Result of summarizing one or more messages (Phase 4.6)."""

    summaries: list[dict[str, Any]] = Field(
        default_factory=list,
        description="One entry per message: id, subject, sender, and its summary text",
    )
    total_summarized: int = Field(default=0, description="How many messages were summarized")


class GmailDraftResult(BaseModel):
    """Result of creating a draft (Phase 4.7)."""

    draft_id: str = Field(..., description="Gmail draft identifier, used to send it later")
    message_id: str = Field(default="", description="Identifier of the message inside the draft")
    to: list[str] = Field(default_factory=list, description="Recipients the draft is addressed to")
    subject: str = Field(default="", description="Subject line of the draft")
    body_preview: str = Field(default="", description="Opening of the draft body, for confirmation")
    thread_id: str = Field(default="", description="Thread this draft replies to, if it is a reply")


class GmailSendResult(BaseModel):
    """Result of sending a message (Phase 4.9), verified against Gmail's response."""

    message_id: str = Field(..., description="Identifier Gmail assigned to the sent message")
    thread_id: str = Field(default="", description="Thread the sent message belongs to")
    to: list[str] = Field(default_factory=list, description="Recipients it was sent to")
    subject: str = Field(default="", description="Subject line that was sent")
    verified: bool = Field(
        default=False,
        description="Whether Gmail confirmed the message exists in SENT after the send",
    )
    verification_detail: str = Field(default="", description="What the verification check found")


class GmailConnectionStatus(BaseModel):
    """Whether Gmail is usable, and if not, which step is missing."""

    configured: bool = Field(..., description="Whether OAuth client credentials are present")
    connected: bool = Field(..., description="Whether an account has been authorized")
    account_email: str | None = Field(default=None, description="Address of the connected account")
    scopes: list[str] = Field(default_factory=list, description="Scopes the stored authorization covers")
    connected_at: datetime | None = Field(default=None, description="When the account was connected")


# ==========================================
# Tool argument schemas
# ==========================================


class GmailInboxArgs(BaseModel):
    """Arguments for reading the inbox (Phase 4.3/4.5)."""

    model_config = {"extra": "ignore"}

    max_results: int = Field(
        default=DEFAULT_MAX_RESULTS,
        ge=1,
        le=MAX_RESULTS_LIMIT,
        description="How many messages to return, newest first",
    )
    filters: list[MessageFilter] = Field(
        default_factory=list,
        description="Narrow to unread, important, starred, or messages with attachments",
    )
    include_body: bool = Field(
        default=False,
        description="Fetch full message bodies as well as headers. Slower; only when the text is needed.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Accept the shapes a language model actually produces.

        A single filter arrives as a bare string often enough ("unread" rather than
        ["unread"]) that rejecting it would fail real requests for a formatting detail,
        and `count`/`limit` are used interchangeably with `max_results`.
        """
        if not isinstance(data, dict):
            return data

        filters = data.get("filters")
        if isinstance(filters, str):
            data["filters"] = [filters]

        if data.get("max_results") is None:
            for alias in ("count", "limit", "n", "number"):
                if data.get(alias) is not None:
                    data["max_results"] = data[alias]
                    break

        return data


class GmailSearchArgs(BaseModel):
    """Arguments for searching mail by sender, keyword, or date (Phase 4.4)."""

    model_config = {"extra": "ignore"}

    query: str = Field(default="", description="Free-text keywords to search for")
    sender: str | None = Field(default=None, description="Only messages from this address or name")
    subject: str | None = Field(default=None, description="Only messages whose subject contains this")
    after: str | None = Field(default=None, description="Only messages after this date (YYYY/MM/DD)")
    before: str | None = Field(default=None, description="Only messages before this date (YYYY/MM/DD)")
    filters: list[MessageFilter] = Field(default_factory=list, description="Additional filters to apply")
    max_results: int = Field(default=DEFAULT_MAX_RESULTS, ge=1, le=MAX_RESULTS_LIMIT)
    include_body: bool = Field(default=False, description="Fetch full bodies as well as headers")

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Map the aliases a language model reaches for onto the real fields."""
        if not isinstance(data, dict):
            return data

        if not data.get("query"):
            for alias in ("keyword", "keywords", "search", "text", "q"):
                if data.get(alias):
                    data["query"] = data[alias]
                    break

        if not data.get("sender"):
            for alias in ("from", "from_address", "from_email"):
                if data.get(alias):
                    data["sender"] = data[alias]
                    break

        filters = data.get("filters")
        if isinstance(filters, str):
            data["filters"] = [filters]

        return data

    @model_validator(mode="after")
    def require_something_to_search_on(self) -> GmailSearchArgs:
        """Reject a search with no criteria at all.

        Without this the query is empty and Gmail happily returns the whole mailbox,
        which looks like a working search returning wrong results rather than an error.
        """
        if not any([self.query.strip(), self.sender, self.subject, self.after, self.before, self.filters]):
            raise ValueError("A search needs at least one of: query, sender, subject, after, before, or a filter.")
        return self


class GmailSummarizeArgs(BaseModel):
    """Arguments for summarizing messages (Phase 4.6)."""

    model_config = {"extra": "ignore"}

    message_ids: list[str] = Field(
        default_factory=list,
        description="Specific messages to summarize. If empty, the most recent ones are used.",
    )
    query: str | None = Field(default=None, description="Summarize messages matching this search instead")
    filters: list[MessageFilter] = Field(default_factory=list, description="Filters applied when selecting messages")
    max_results: int = Field(default=5, ge=1, le=20, description="How many messages to summarize at most")

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Accept a single id or a bare filter string without failing validation."""
        if not isinstance(data, dict):
            return data

        ids = data.get("message_ids")
        if isinstance(ids, str):
            data["message_ids"] = [ids]
        if not data.get("message_ids") and isinstance(data.get("message_id"), str):
            data["message_ids"] = [data["message_id"]]

        filters = data.get("filters")
        if isinstance(filters, str):
            data["filters"] = [filters]

        return data


class GmailDraftArgs(BaseModel):
    """Arguments for creating a draft email or reply (Phase 4.7)."""

    model_config = {"extra": "ignore"}

    to: list[str] = Field(default_factory=list, description="Recipient email addresses")
    subject: str = Field(default="", description="Subject line")
    body: str = Field(default="", description="Plain-text body of the message")
    cc: list[str] = Field(default_factory=list, description="Carbon-copy recipients")
    bcc: list[str] = Field(default_factory=list, description="Blind carbon-copy recipients")
    reply_to_message_id: str | None = Field(
        default=None,
        description="Message being replied to. Keeps the draft in that thread.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Accept single recipients as bare strings and the aliases models reach for."""
        if not isinstance(data, dict):
            return data

        for field in ("to", "cc", "bcc"):
            value = data.get(field)
            if isinstance(value, str):
                # "a@b.com, c@d.com" is a single string as often as it is a list.
                data[field] = [part.strip() for part in value.split(",") if part.strip()]

        if not data.get("to"):
            for alias in ("recipient", "recipients", "to_address", "email"):
                value = data.get(alias)
                if isinstance(value, str):
                    data["to"] = [part.strip() for part in value.split(",") if part.strip()]
                    break
                if isinstance(value, list) and value:
                    data["to"] = value
                    break

        if not data.get("body"):
            for alias in ("message", "text", "content"):
                if data.get(alias):
                    data["body"] = data[alias]
                    break

        return data

    @model_validator(mode="after")
    def validate_recipients(self) -> GmailDraftArgs:
        """A draft with no valid recipient cannot become a send, so fail here."""
        if not self.to:
            raise ValueError("A draft needs at least one recipient.")
        for address in [*self.to, *self.cc, *self.bcc]:
            if not is_valid_email(address):
                raise ValueError(f"'{address}' is not a valid email address.")
        return self


class GmailSendArgs(BaseModel):
    """Arguments for sending mail (Phase 4.9).

    Sending accepts either an existing draft id or a full message. The draft path is
    what the agent normally uses: draft first, show the user, send the exact thing they
    approved - so what gets sent is what was confirmed, not a regenerated near-copy.
    """

    model_config = {"extra": "ignore"}

    draft_id: str | None = Field(default=None, description="Existing draft to send as-is")
    to: list[str] = Field(default_factory=list, description="Recipients, when sending without a draft")
    subject: str = Field(default="", description="Subject line, when sending without a draft")
    body: str = Field(default="", description="Body text, when sending without a draft")
    cc: list[str] = Field(default_factory=list, description="Carbon-copy recipients")
    bcc: list[str] = Field(default_factory=list, description="Blind carbon-copy recipients")
    reply_to_message_id: str | None = Field(default=None, description="Message being replied to")

    @model_validator(mode="before")
    @classmethod
    def normalize_arguments(cls, data: Any) -> Any:
        """Share the draft argument shapes - the same model produces both."""
        return GmailDraftArgs.normalize_arguments(data)

    @model_validator(mode="after")
    def require_draft_or_message(self) -> GmailSendArgs:
        """Either send a known draft, or a message complete enough to be one."""
        if self.draft_id:
            return self
        if not self.to:
            raise ValueError("Sending needs either a draft_id or at least one recipient.")
        for address in [*self.to, *self.cc, *self.bcc]:
            if not is_valid_email(address):
                raise ValueError(f"'{address}' is not a valid email address.")
        return self

    @property
    def recipient_summary(self) -> str:
        """Recipients as one string, for confirmation prompts and target binding."""
        return ", ".join(self.to)
