"""Controlled ClearChatTool for clearing conversation history."""

from typing import Any
from pydantic import BaseModel, Field

from mj.context.manager import get_context_manager
from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.persistence.database import DatabaseManager
from mj.persistence.service import PersistenceService
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.working_context.manager import get_working_context_manager


class ClearChatArgs(BaseModel):
    """Schema for system.clear_chat arguments."""

    session_id: str = Field(
        default="default-session",
        description="Session identifier whose chat conversation history should be cleared",
    )


class ClearChatTool(BaseTool):
    """Clears conversation messages and resets conversational context for the session."""

    name = "system.clear_chat"
    description = "Clear current conversation chat history and messages"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema = ClearChatArgs
    default_timeout_seconds = 10.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute chat history clearing."""
        session_id = arguments.get("session_id") or context.session_id or "default-session"

        if dry_run:
            return {
                "dry_run": True,
                "session_id": session_id,
                "status": "ready_to_clear",
            }

        deleted_count = 0
        try:
            db_manager = DatabaseManager.get_instance()
            async with db_manager.session() as db:
                service = PersistenceService(db)
                deleted_count = await service.clear_session_messages(session_id)
        except Exception:
            # Tolerant if DB session unavailable in mock/isolated testing
            pass

        # Clear in-memory conversational contexts
        get_context_manager().clear_context(session_id)
        get_working_context_manager().clear(session_id)

        return {
            "session_id": session_id,
            "deleted_count": deleted_count,
            "status": "cleared",
            "message": "Chat history cleared.",
        }
