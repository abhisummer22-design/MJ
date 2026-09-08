"""Gmail orchestration: connection, reading, filtering, summarizing, drafting, sending.

Covers Phase 4.3 through 4.9. The service owns the token lifecycle so no caller has to
think about expiry, builds Gmail search queries from MJ's own filter vocabulary, and
verifies every write against what Gmail says came back (Phase 4.10).
"""

from __future__ import annotations

from typing import Any

from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger
from mj.gmail.errors import (
    GmailError,
    GmailInvalidRecipientError,
    GmailNotConfiguredError,
    GmailNotConnectedError,
)
from mj.gmail.models import (
    FILTER_QUERY_FRAGMENTS,
    GmailConnectionStatus,
    GmailDraftResult,
    GmailListResult,
    GmailMessage,
    GmailSendResult,
    GmailSummaryResult,
    MessageFilter,
    is_valid_email,
)
from mj.gmail.oauth import GmailOAuthFlow
from mj.gmail.provider import GmailProvider, build_mime_message
from mj.gmail.token_store import GmailToken, GmailTokenStore, get_token_store
from mj.gmail.verifier import GmailVerifier

logger = get_logger("mj.gmail.service")

SUMMARY_TIMEOUT_SECONDS = 25
SUMMARY_BODY_CHAR_LIMIT = 6000
"""How much of a message body is sent to the model for summarizing. Long threads and
newsletters can run to tens of thousands of characters; past a few thousand the summary
does not improve, and the request gets slow and expensive."""

_SUMMARY_PROMPT = (
    "Summarize this email in two or three sentences. State what it is about and what, if "
    "anything, the reader is being asked to do. Do not add greetings, do not repeat the "
    "subject line, and do not invent details that are not in the message."
)


def build_query(
    *,
    query: str = "",
    sender: str | None = None,
    subject: str | None = None,
    after: str | None = None,
    before: str | None = None,
    filters: list[MessageFilter] | None = None,
    in_inbox: bool = False,
) -> str:
    """Compose a Gmail search query from MJ's filter vocabulary (Phase 4.4/4.5).

    Filters are pushed into the query rather than applied to the results, so asking for
    "5 unread" returns 5 unread messages instead of whichever of the newest 5 happened to
    be unread.
    """
    parts: list[str] = []
    if in_inbox:
        parts.append("in:inbox")
    for message_filter in filters or []:
        fragment = FILTER_QUERY_FRAGMENTS.get(message_filter)
        if fragment:
            parts.append(fragment)
    if sender:
        parts.append(f"from:{sender}")
    if subject:
        parts.append(f'subject:"{subject}"')
    if after:
        parts.append(f"after:{after}")
    if before:
        parts.append(f"before:{before}")
    if query.strip():
        parts.append(query.strip())
    return " ".join(parts)


class GmailService:
    """Everything MJ does with Gmail, on top of a provider and a token store."""

    def __init__(
        self,
        settings: Settings | None = None,
        token_store: GmailTokenStore | None = None,
        provider: GmailProvider | None = None,
        verifier: GmailVerifier | None = None,
        ai_provider_factory: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.token_store = token_store or get_token_store()
        self.verifier = verifier or GmailVerifier()
        self.provider = provider or GmailProvider(access_token_provider=self._valid_access_token)
        self._ai_provider_factory = ai_provider_factory

    @property
    def oauth(self) -> GmailOAuthFlow:
        """Build the OAuth flow from the credentials as they stand right now.

        Deliberately not cached on the instance. This service is a process-wide singleton,
        while the settings route mutates the live `Settings` object when the user saves
        credentials - so a flow built once at construction kept the values from before the
        save, and "Connect Gmail" answered "Gmail is not set up yet" until the engine was
        restarted. Reading them per call is what makes the save take effect immediately,
        which is what the settings screen promises.
        """
        return GmailOAuthFlow(
            client_id=getattr(self.settings, "GMAIL_CLIENT_ID", None),
            client_secret=getattr(self.settings, "GMAIL_CLIENT_SECRET", None),
        )

    # ==========================================
    # Connection (4.1 / 4.2)
    # ==========================================

    def status(self) -> GmailConnectionStatus:
        """Report whether Gmail is set up and connected, without contacting Google."""
        token = self.token_store.load()
        return GmailConnectionStatus(
            configured=self.oauth.is_configured,
            connected=token is not None,
            account_email=token.account_email if token else None,
            scopes=token.scopes if token else [],
            connected_at=token.connected_at if token else None,
        )

    async def connect(self) -> GmailConnectionStatus:
        """Run the full authorization flow and store the resulting tokens.

        Blocks until the user finishes (or abandons) the consent screen, so callers should
        treat this as a long-running operation rather than a quick request.
        """
        if not self.oauth.is_configured:
            raise GmailNotConfiguredError()

        pending = await self.oauth.start()
        logger.info("Gmail authorization started; waiting for callback on port %d", pending.port)

        import webbrowser

        # Opening it here rather than handing the URL back means the user's next action is
        # picking an account, not copying a link. The URL is still returned by the route
        # for the case where no browser can be opened (headless, or a locked-down desktop).
        try:
            webbrowser.open(pending.authorization_url)
        except Exception:
            logger.debug("Could not open a browser for Gmail consent", exc_info=True)

        code = await self.oauth.wait_for_code(pending)
        payload = await self.oauth.exchange_code(code, pending)
        token = GmailToken.from_token_response(payload)

        # Ask Gmail who this actually is, rather than trusting anything the client sent:
        # the account the user picked on the consent screen is the authoritative answer.
        self.token_store.save(token)
        try:
            profile = await self.provider.get_profile()
            token.account_email = str(profile.get("emailAddress", ""))
            self.token_store.save(token)
        except GmailError:
            logger.warning("Connected to Gmail but could not read the account address", exc_info=True)

        logger.info("Gmail connected for %s", token.account_email or "unknown account")
        return self.status()

    def disconnect(self) -> bool:
        """Forget the stored authorization. Returns whether there was one."""
        removed = self.token_store.clear()
        if removed:
            logger.info("Gmail account disconnected and stored authorization deleted")
        return removed

    async def _valid_access_token(self) -> str:
        """Return a usable access token, refreshing it first if it is about to expire."""
        token = self.token_store.load()
        if token is None:
            raise GmailNotConnectedError()
        if not token.is_expired:
            return token.access_token

        payload = await self.oauth.refresh(token.refresh_token)
        refreshed = GmailToken.from_token_response(
            payload,
            refresh_token=token.refresh_token,
            account_email=token.account_email,
            connected_at=token.connected_at,
        )
        self.token_store.save(refreshed)
        logger.debug("Refreshed the Gmail access token")
        return refreshed.access_token

    def _require_connected(self) -> None:
        if not self.oauth.is_configured:
            raise GmailNotConfiguredError()
        if not self.token_store.is_connected():
            raise GmailNotConnectedError()

    # ==========================================
    # Reading (4.3 / 4.4 / 4.5)
    # ==========================================

    async def list_inbox(
        self,
        max_results: int = 10,
        filters: list[MessageFilter] | None = None,
        include_body: bool = False,
    ) -> GmailListResult:
        """Return recent inbox messages, newest first (Phase 4.3)."""
        self._require_connected()
        query = build_query(filters=filters, in_inbox=True)
        return await self._run_query(query, max_results, include_body)

    async def search(
        self,
        *,
        query: str = "",
        sender: str | None = None,
        subject: str | None = None,
        after: str | None = None,
        before: str | None = None,
        filters: list[MessageFilter] | None = None,
        max_results: int = 10,
        include_body: bool = False,
    ) -> GmailListResult:
        """Search mail by sender, keyword, subject, or date (Phase 4.4)."""
        self._require_connected()
        gmail_query = build_query(
            query=query,
            sender=sender,
            subject=subject,
            after=after,
            before=before,
            filters=filters,
        )
        return await self._run_query(gmail_query, max_results, include_body)

    async def _run_query(self, query: str, max_results: int, include_body: bool) -> GmailListResult:
        message_ids = await self.provider.list_message_ids(query, max_results)
        messages = await self.provider.get_messages(message_ids, include_body=include_body)

        verified, detail = self.verifier.verify_list(query, messages)
        if not verified:
            logger.warning("Gmail list verification failed: %s", detail)

        token = self.token_store.load()
        return GmailListResult(
            messages=messages,
            total_returned=len(messages),
            query=query,
            account_email=token.account_email if token else "",
        )

    # ==========================================
    # Summaries (4.6)
    # ==========================================

    async def summarize(
        self,
        message_ids: list[str] | None = None,
        query: str | None = None,
        filters: list[MessageFilter] | None = None,
        max_results: int = 5,
    ) -> GmailSummaryResult:
        """Summarize specific messages, or the most recent ones matching a search."""
        self._require_connected()

        if message_ids:
            messages = await self.provider.get_messages(message_ids, include_body=True)
        else:
            listing = await self._run_query(
                build_query(query=query or "", filters=filters, in_inbox=not query),
                max_results,
                include_body=True,
            )
            messages = listing.messages

        summaries = [await self._summarize_one(message) for message in messages]
        return GmailSummaryResult(summaries=summaries, total_summarized=len(summaries))

    async def _summarize_one(self, message: GmailMessage) -> dict[str, Any]:
        summary = await self._ai_summary(message)
        return {
            "id": message.id,
            "subject": message.subject,
            "sender": message.sender,
            "summary": summary,
        }

    async def _ai_summary(self, message: GmailMessage) -> str:
        """Summarize one message, falling back to Gmail's own snippet.

        The fallback matters: with no model reachable, a snippet is a worse summary but
        still a true one, whereas failing the whole request would make "summarize my
        mail" unusable whenever the AI provider is down.
        """
        body = (message.body_text or message.snippet or "").strip()
        if not body:
            return "(This message has no readable text.)"

        provider = self._get_ai_provider()
        if provider is None:
            return message.snippet or body[:300]

        from mj.ai.base import AIRequest, ChatMessagePayload

        content = f"Subject: {message.subject}\nFrom: {message.sender}\n\n{body[:SUMMARY_BODY_CHAR_LIMIT]}"
        try:
            response = await provider.generate(
                AIRequest(
                    model="",
                    messages=[
                        ChatMessagePayload(role="system", content=_SUMMARY_PROMPT),
                        ChatMessagePayload(role="user", content=content),
                    ],
                    temperature=0.2,
                    max_tokens=300,
                    stream=False,
                )
            )
        except Exception:
            logger.warning("Gmail summary generation failed; using the snippet", exc_info=True)
            return message.snippet or body[:300]

        return (response.content or "").strip() or message.snippet or body[:300]

    def _get_ai_provider(self) -> Any | None:
        if self._ai_provider_factory is not None:
            return self._ai_provider_factory()
        try:
            from mj.ai import get_ai_provider

            settings = get_settings()
            # Same guard the planner uses: tests must not reach the network, and an
            # unconfigured provider chain would spend its full retry budget failing.
            if settings.APP_ENV == "test" or not settings.is_ai_configured:
                return None
            return get_ai_provider(settings, timeout_override=SUMMARY_TIMEOUT_SECONDS)
        except Exception:
            logger.warning("No AI provider available for Gmail summaries", exc_info=True)
            return None

    # ==========================================
    # Drafting and sending (4.7 / 4.9)
    # ==========================================

    async def create_draft(
        self,
        *,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        reply_to_message_id: str | None = None,
    ) -> GmailDraftResult:
        """Create a draft, optionally as a reply inside an existing thread (Phase 4.7)."""
        self._require_connected()
        self._validate_recipients([*to, *(cc or []), *(bcc or [])])

        thread_id, in_reply_to, references, subject = await self._reply_context(reply_to_message_id, subject)

        raw = build_mime_message(
            to=to,
            subject=subject,
            body=body,
            cc=cc,
            bcc=bcc,
            in_reply_to=in_reply_to,
            references=references,
        )
        response = await self.provider.create_draft(raw, thread_id=thread_id)

        verified, detail = self.verifier.verify_draft(response)
        if not verified:
            raise GmailError(f"Draft was not created properly: {detail}", code="GMAIL_DRAFT_FAILED")

        return GmailDraftResult(
            draft_id=str(response.get("id", "")),
            message_id=str((response.get("message") or {}).get("id", "")),
            to=to,
            subject=subject,
            body_preview=body[:200],
            thread_id=thread_id or "",
        )

    async def send(
        self,
        *,
        draft_id: str | None = None,
        to: list[str] | None = None,
        subject: str = "",
        body: str = "",
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        reply_to_message_id: str | None = None,
    ) -> GmailSendResult:
        """Send mail, either an existing draft or a message built here (Phase 4.9).

        Sending a draft by id is the path the agent normally takes, because it sends the
        exact bytes the user was shown and approved rather than a freshly generated
        message that merely resembles it.
        """
        self._require_connected()

        if draft_id:
            draft = await self.provider.get_draft(draft_id)
            recipients, draft_subject = self._describe_draft(draft)
            response = await self.provider.send_draft(draft_id)
            sent_to, sent_subject = recipients, draft_subject
        else:
            recipients = list(to or [])
            self._validate_recipients([*recipients, *(cc or []), *(bcc or [])])
            thread_id, in_reply_to, references, subject = await self._reply_context(reply_to_message_id, subject)
            raw = build_mime_message(
                to=recipients,
                subject=subject,
                body=body,
                cc=cc,
                bcc=bcc,
                in_reply_to=in_reply_to,
                references=references,
            )
            response = await self.provider.send_message(raw, thread_id=thread_id)
            sent_to, sent_subject = recipients, subject

        verified, detail = await self.verifier.verify_send(response, self.provider)
        return GmailSendResult(
            message_id=str(response.get("id", "")),
            thread_id=str(response.get("threadId", "")),
            to=sent_to,
            subject=sent_subject,
            verified=verified,
            verification_detail=detail,
        )

    async def _reply_context(
        self,
        reply_to_message_id: str | None,
        subject: str,
    ) -> tuple[str | None, str | None, str | None, str]:
        """Work out the threading headers and subject for a reply.

        Returns (thread_id, In-Reply-To, References, subject). For a new message these are
        all empty and the subject is returned untouched.
        """
        if not reply_to_message_id:
            return None, None, None, subject

        original = await self.provider.get_message(reply_to_message_id, include_body=False)
        raw_message_id = original.message_id_header or None

        # "Re: Re: Re:" is what happens without this check, since every reply in a long
        # thread would prefix the previous subject again.
        reply_subject = subject or (
            original.subject if original.subject.lower().startswith("re:") else f"Re: {original.subject}"
        )
        return original.thread_id or None, raw_message_id, raw_message_id, reply_subject

    @staticmethod
    def _describe_draft(draft: dict[str, Any]) -> tuple[list[str], str]:
        """Pull recipients and subject out of a draft, for reporting what was sent."""
        from mj.gmail.provider import _header, parse_message

        message = draft.get("message") or {}
        payload = message.get("payload") or {}
        headers = payload.get("headers") or []
        to_header = _header(headers, "To")
        recipients = [part.strip() for part in to_header.split(",") if part.strip()]
        if not recipients and message:
            parsed = parse_message(message)
            recipients = parsed.recipients
        return recipients, _header(headers, "Subject")

    @staticmethod
    def _validate_recipients(addresses: list[str]) -> None:
        """Reject malformed addresses before anything leaves the machine."""
        for address in addresses:
            if not is_valid_email(address):
                raise GmailInvalidRecipientError(address)


_default_service: GmailService | None = None


def get_gmail_service() -> GmailService:
    """Return the process-wide Gmail service."""
    global _default_service
    if _default_service is None:
        _default_service = GmailService()
    return _default_service


def reset_gmail_service() -> None:
    """Drop the cached service so the next call rebuilds it (used by tests)."""
    global _default_service
    _default_service = None
