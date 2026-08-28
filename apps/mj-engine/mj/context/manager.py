"""ContextManager orchestrating conversational context, turns, references, and actions."""

import uuid
from functools import lru_cache

from mj.context.models import (
    ActionRecord,
    ContextReference,
    ConversationContext,
    DialogueTurn,
)
from mj.context.policy import (
    CONTEXT_MAX_ACTIONS,
    CONTEXT_MAX_REFERENCES,
    CONTEXT_MAX_TURNS,
)
from mj.context.resolver import ReferenceResolver
from mj.context.tracker import TurnTracker
from mj.domain.common import utc_now
from mj.nlp.models import NormalizedInput


class ContextManager:
    """In-memory session context manager maintaining conversational continuity."""

    def __init__(
        self,
        resolver: ReferenceResolver | None = None,
        tracker: TurnTracker | None = None,
    ) -> None:
        self._contexts: dict[str, ConversationContext] = {}
        self.resolver = resolver or ReferenceResolver()
        self.tracker = tracker or TurnTracker()

    def get_or_create_context(
        self,
        session_id: str = "default-session",
        conversation_id: str | None = None,
    ) -> ConversationContext:
        """Retrieve existing context for session or instantiate a clean new one."""
        if session_id not in self._contexts:
            self._contexts[session_id] = ConversationContext(
                session_id=session_id,
                conversation_id=conversation_id,
            )
        elif conversation_id and not self._contexts[session_id].conversation_id:
            self._contexts[session_id].conversation_id = conversation_id
        return self._contexts[session_id]

    def record_user_turn(
        self,
        session_id: str,
        normalized_input: NormalizedInput,
    ) -> tuple[ConversationContext, list[ContextReference]]:
        """Record user dialogue turn, update contextual subjects, and resolve references."""
        context = self.get_or_create_context(
            session_id=session_id,
            conversation_id=normalized_input.conversation_id,
        )

        turn_number = len(context.recent_turns) + 1
        user_text = normalized_input.normalized_text

        # 1. Detect references in current user text
        raw_references = self.resolver.detect_references(user_text, turn_number=turn_number)

        # 2. Resolve references against current context state
        resolved_references = [self.resolver.resolve_reference(ref, context) for ref in raw_references]

        # 3. Update context state with explicit subjects / corrections from current utterance
        self.tracker.update_context_from_input(user_text, context)

        # 4. Create and append new dialogue turn
        turn = DialogueTurn(
            turn_id=f"turn-{turn_number}-{uuid.uuid4().hex[:8]}",
            turn_number=turn_number,
            user_text=user_text,
            normalized_input=normalized_input,
            active_subject=context.active_subject,
        )

        context.recent_turns.append(turn)
        if len(context.recent_turns) > CONTEXT_MAX_TURNS:
            context.recent_turns = context.recent_turns[-CONTEXT_MAX_TURNS:]

        # 5. Record recent references
        if resolved_references:
            context.recent_references.extend(resolved_references)
            if len(context.recent_references) > CONTEXT_MAX_REFERENCES:
                context.recent_references = context.recent_references[-CONTEXT_MAX_REFERENCES:]

        # 6. Update general context fields
        context.last_user_input = user_text
        if normalized_input.is_command:
            context.last_command = user_text
        context.updated_at = utc_now()

        return context, resolved_references

    def record_assistant_turn(
        self,
        session_id: str,
        assistant_text: str,
    ) -> ConversationContext:
        """Record assistant response against the most recent dialogue turn."""
        context = self.get_or_create_context(session_id=session_id)

        if context.recent_turns:
            context.recent_turns[-1].assistant_text = assistant_text

        context.last_assistant_response = assistant_text
        context.updated_at = utc_now()
        return context

    def set_active_subject(self, session_id: str, subject: str) -> None:
        """Explicitly set current active subject."""
        context = self.get_or_create_context(session_id)
        context.active_subject = subject
        context.updated_at = utc_now()

    def set_active_application(self, session_id: str, app_name: str) -> None:
        """Explicitly set active software application."""
        context = self.get_or_create_context(session_id)
        context.active_application = app_name
        context.active_subject = app_name
        if app_name not in context.active_candidates:
            context.active_candidates.append(app_name)
        context.updated_at = utc_now()

    def set_active_website(self, session_id: str, website: str) -> None:
        """Explicitly set active website."""
        context = self.get_or_create_context(session_id)
        context.active_website = website
        context.active_subject = website
        if website not in context.active_candidates:
            context.active_candidates.append(website)
        context.updated_at = utc_now()

    def add_candidate(self, session_id: str, candidate: str) -> None:
        """Add an entity candidate to active context."""
        context = self.get_or_create_context(session_id)
        if candidate not in context.active_candidates:
            context.active_candidates.append(candidate)
        context.updated_at = utc_now()

    def add_recent_action(
        self,
        session_id: str,
        action_text: str,
        target: str | None = None,
    ) -> None:
        """Log a conversational action record."""
        context = self.get_or_create_context(session_id)
        action = ActionRecord(action_text=action_text, target=target)
        context.recent_actions.append(action)
        if len(context.recent_actions) > CONTEXT_MAX_ACTIONS:
            context.recent_actions = context.recent_actions[-CONTEXT_MAX_ACTIONS:]
        context.updated_at = utc_now()

    def clear_context(self, session_id: str) -> None:
        """Remove in-memory context for a given session."""
        self._contexts.pop(session_id, None)


@lru_cache
def get_context_manager() -> ContextManager:
    """Return cached singleton instance of ContextManager."""
    return ContextManager()
