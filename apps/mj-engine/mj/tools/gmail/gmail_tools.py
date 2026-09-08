"""Gmail tools exposed to the agent (Phase 4).

Reading is separated from writing, and drafting from sending, on purpose: the risk
classification and confirmation policy attach to the tool name, so "read my inbox" and
"send this email" cannot end up sharing a permission decision. `gmail.send` is the only
one that reaches outside the machine, and it is the only one that requires confirmation
(see DEFAULT_TOOL_POLICIES in mj.security.risk).
"""

from typing import Any

from mj.domain.enums import RiskLevel, SideEffectType
from mj.execution.models import ExecutionContext
from mj.gmail.models import (
    GmailDraftArgs,
    GmailInboxArgs,
    GmailSearchArgs,
    GmailSendArgs,
    GmailSummarizeArgs,
)
from mj.gmail.service import GmailService, get_gmail_service
from mj.tools.base import BaseTool


class _GmailTool(BaseTool):
    """Shared construction so every Gmail tool talks to the same service instance."""

    def __init__(self, service: GmailService | None = None) -> None:
        self._service = service

    @property
    def service(self) -> GmailService:
        return self._service or get_gmail_service()


class GmailInboxTool(_GmailTool):
    """Read recent inbox messages (Phase 4.3/4.5)."""

    name: str = "gmail.inbox"
    description: str = (
        "Read the most recent messages in the connected Gmail inbox. Use for 'check my email', "
        "'any new mail', 'unread emails'. Supports filters: unread, important, starred, "
        "has_attachment. Returns senders, subjects and previews; set include_body only when the "
        "full text is actually needed."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.READ_ONLY
    args_schema: type[GmailInboxArgs] = GmailInboxArgs
    default_timeout_seconds: float = 30.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = GmailInboxArgs.model_validate(arguments)
        if dry_run:
            return {
                "dry_run": True,
                "action": "list_inbox",
                "max_results": args.max_results,
                "filters": [f.value for f in args.filters],
            }
        result = await self.service.list_inbox(
            max_results=args.max_results,
            filters=args.filters,
            include_body=args.include_body,
        )
        return result.model_dump(mode="json")


class GmailSearchTool(_GmailTool):
    """Search mail by sender, keyword, subject, or date (Phase 4.4)."""

    name: str = "gmail.search"
    description: str = (
        "Search the connected Gmail account by keyword, sender, subject, or date range. Use for "
        "'emails from X', 'find the mail about Y', 'mail from last week'. Dates use YYYY/MM/DD. "
        "Prefer this over gmail.inbox whenever the user names who or what they are looking for."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.READ_ONLY
    args_schema: type[GmailSearchArgs] = GmailSearchArgs
    default_timeout_seconds: float = 30.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = GmailSearchArgs.model_validate(arguments)
        if dry_run:
            return {"dry_run": True, "action": "search", "query": args.query, "sender": args.sender}
        result = await self.service.search(
            query=args.query,
            sender=args.sender,
            subject=args.subject,
            after=args.after,
            before=args.before,
            filters=args.filters,
            max_results=args.max_results,
            include_body=args.include_body,
        )
        return result.model_dump(mode="json")


class GmailSummarizeTool(_GmailTool):
    """Summarize long messages (Phase 4.6)."""

    name: str = "gmail.summarize"
    description: str = (
        "Summarize one or more emails into a few sentences each. Use for 'summarize my emails', "
        "'what does this mail say', 'catch me up on my inbox'. Give message_ids for specific "
        "messages, or a query/filters to summarize the most recent matching ones."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.READ_ONLY
    args_schema: type[GmailSummarizeArgs] = GmailSummarizeArgs
    default_timeout_seconds: float = 60.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = GmailSummarizeArgs.model_validate(arguments)
        if dry_run:
            return {"dry_run": True, "action": "summarize", "message_ids": args.message_ids, "query": args.query}
        result = await self.service.summarize(
            message_ids=args.message_ids,
            query=args.query,
            filters=args.filters,
            max_results=args.max_results,
        )
        return result.model_dump(mode="json")


class GmailDraftTool(_GmailTool):
    """Create a draft email or reply (Phase 4.7)."""

    name: str = "gmail.draft"
    description: str = (
        "Write an email and save it as a Gmail draft WITHOUT sending it. Use for 'draft an email "
        "to X', and as the first step whenever the user wants to send something - draft it, show "
        "them, then use gmail.send with the draft_id once they approve."
    )
    risk_level: RiskLevel = RiskLevel.MEDIUM
    # A draft is written to the account but nothing leaves it, and the user can delete it -
    # which is exactly what REVERSIBLE means here, and why it does not need confirmation.
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[GmailDraftArgs] = GmailDraftArgs
    default_timeout_seconds: float = 30.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = GmailDraftArgs.model_validate(arguments)
        if dry_run:
            return {"dry_run": True, "action": "draft", "to": args.to, "subject": args.subject}
        result = await self.service.create_draft(
            to=args.to,
            subject=args.subject,
            body=args.body,
            cc=args.cc,
            bcc=args.bcc,
            reply_to_message_id=args.reply_to_message_id,
        )
        return result.model_dump(mode="json")


class GmailSendTool(_GmailTool):
    """Send an email, after confirmation (Phase 4.8/4.9)."""

    name: str = "gmail.send"
    description: str = (
        "Send an email from the connected Gmail account. This reaches real people and cannot be "
        "undone, so it always requires the user's explicit confirmation first. Prefer sending an "
        "existing draft_id created with gmail.draft, so what is sent is exactly what was approved."
    )
    risk_level: RiskLevel = RiskLevel.HIGH
    side_effect: SideEffectType = SideEffectType.EXTERNAL_COMMUNICATION
    args_schema: type[GmailSendArgs] = GmailSendArgs
    default_timeout_seconds: float = 45.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = GmailSendArgs.model_validate(arguments)
        if dry_run:
            # A dry run of a send must describe the mail without producing it anywhere -
            # not even as a draft, which would leave a real artifact in the account.
            return {
                "dry_run": True,
                "action": "send",
                "draft_id": args.draft_id,
                "to": args.to,
                "subject": args.subject,
            }
        result = await self.service.send(
            draft_id=args.draft_id,
            to=args.to,
            subject=args.subject,
            body=args.body,
            cc=args.cc,
            bcc=args.bcc,
            reply_to_message_id=args.reply_to_message_id,
        )
        return result.model_dump(mode="json")
