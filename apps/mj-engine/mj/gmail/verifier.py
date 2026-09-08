"""Verification of Gmail service responses (Phase 4.10).

The point of verifying a send is that Gmail returning HTTP 200 is not the same as a
message existing in the account's SENT mail. The API can accept a request and still have
produced nothing MJ can point at, and "sent successfully" is exactly the claim a user
must be able to trust. So a send is only reported as verified when the message it claims
to have created can be read back with the SENT label on it.
"""

from __future__ import annotations

from typing import Any

from mj.core.logging import get_logger
from mj.gmail.errors import GmailError
from mj.gmail.models import GmailMessage

logger = get_logger("mj.gmail.verifier")


class GmailVerifier:
    """Checks that Gmail's responses actually describe what was asked for."""

    def verify_list(self, query: str, messages: list[GmailMessage]) -> tuple[bool, str]:
        """Verify a list/search response.

        Zero results is a valid answer, not a failure - an empty inbox and a broken query
        look identical if emptiness is treated as an error.
        """
        if not messages:
            return True, f"Gmail returned no messages matching '{query}'."

        for message in messages:
            if not message.id:
                return False, "Gmail returned a message with no id."
            if not message.thread_id:
                return False, f"Gmail message '{message.id}' has no thread id."

        return True, f"Verified {len(messages)} messages returned for '{query}'."

    def verify_draft(self, response: dict[str, Any]) -> tuple[bool, str]:
        """Verify that a draft was actually created and has an id to send later."""
        draft_id = str(response.get("id", ""))
        if not draft_id:
            return False, "Gmail accepted the draft but returned no draft id."

        message = response.get("message") or {}
        if not message.get("id"):
            return False, f"Draft '{draft_id}' was created without a message inside it."

        return True, f"Draft '{draft_id}' created."

    async def verify_send(
        self,
        response: dict[str, Any],
        provider: Any,
    ) -> tuple[bool, str]:
        """Verify a send by reading the message back out of the account.

        A failure here does not mean the mail was not sent - it means MJ could not prove
        it was, which is a different sentence and the caller reports it as such rather
        than claiming the send failed.
        """
        message_id = str(response.get("id", ""))
        if not message_id:
            return False, "Gmail returned no message id for the send."

        label_ids = response.get("labelIds")
        if isinstance(label_ids, list) and "SENT" in label_ids:
            return True, f"Gmail confirmed message '{message_id}' is in SENT."

        try:
            sent = await provider.get_message(message_id, include_body=False)
        except GmailError as exc:
            logger.warning("Could not read back sent Gmail message %s: %s", message_id, exc)
            return False, f"Could not read the message back to confirm it was sent ({exc.code})."

        if "SENT" in sent.labels:
            return True, f"Confirmed message '{message_id}' is in SENT."
        return False, f"Message '{message_id}' exists but is not labelled SENT."
