"""WorkingContextManager for managing session-scoped short-term context lifecycles."""

from functools import lru_cache
from typing import Any

from mj.context.models import ConversationContext
from mj.domain.common import utc_now
from mj.entities.models import ResolvedRequest
from mj.working_context.builder import WorkingContextBuilder
from mj.working_context.models import WorkingContext


class WorkingContextManager:
    """Orchestrates short-term working context state across user and assistant turns."""

    def __init__(self, builder: WorkingContextBuilder | None = None) -> None:
        self._contexts: dict[str, WorkingContext] = {}
        self.builder = builder or WorkingContextBuilder()

    def get(self, session_id: str) -> WorkingContext | None:
        """Retrieve existing working context for session or None."""
        return self._contexts.get(session_id)

    def create(self, session_id: str, conversation_id: str | None = None) -> WorkingContext:
        """Instantiate and store a clean new WorkingContext."""
        ctx = WorkingContext(
            session_id=session_id,
            conversation_id=conversation_id,
        )
        self._contexts[session_id] = ctx
        return ctx

    def get_or_create(self, session_id: str, conversation_id: str | None = None) -> WorkingContext:
        """Retrieve active working context or create a new one if missing."""
        if session_id not in self._contexts:
            return self.create(session_id=session_id, conversation_id=conversation_id)
        if conversation_id and not self._contexts[session_id].conversation_id:
            self._contexts[session_id].conversation_id = conversation_id
        return self._contexts[session_id]

    def update(
        self,
        session_id: str,
        resolved_request: ResolvedRequest,
        conversation_context: ConversationContext,
    ) -> WorkingContext:
        """Process incoming user turn and produce updated working context."""
        existing = self.get(session_id)
        updated = self.builder.build(
            session_id=session_id,
            resolved_request=resolved_request,
            conversation_context=conversation_context,
            existing_context=existing,
        )
        self._contexts[session_id] = updated
        return updated

    def record_assistant_response(self, session_id: str, assistant_text: str) -> WorkingContext | None:
        """Record assistant response against the active working context."""
        ctx = self.get(session_id)
        if ctx:
            ctx.last_assistant_response = assistant_text
            ctx.updated_at = utc_now()
        return ctx

    def clear(self, session_id: str) -> None:
        """Remove in-memory working context for a session."""
        self._contexts.pop(session_id, None)

    def snapshot(self, session_id: str) -> dict[str, Any]:
        """Return safe redacted dictionary snapshot of session working context."""
        ctx = self.get(session_id)
        if not ctx:
            return {
                "session_id": session_id,
                "status": "EMPTY",
                "message": "No active working context found.",
            }
        return ctx.to_snapshot()

    def get_reasoning_context(self, session_id: str) -> dict[str, Any]:
        """Return prepared reasoning context for the session."""
        ctx = self.get(session_id)
        if not ctx:
            return {"session_id": session_id, "status": "EMPTY"}
        return ctx.get_reasoning_context()


@lru_cache
def get_working_context_manager() -> WorkingContextManager:
    """Return cached singleton instance of WorkingContextManager."""
    return WorkingContextManager()
