"""What happens after the user answers a confirmation: an approved action runs, a declined one is dropped.

Approving used to do one thing: mark the confirmation row APPROVED. Nothing was listening for that, so a
delete (or any other action that asks first) could be requested and approved and then never happen, and the
task sat waiting for ever. This is the missing half.

* Approved: the stored task is loaded and continued from the step that was waiting, with the approval handed
  to the permission engine, which still checks it is for exactly this tool, target and arguments and has not
  expired. The steps that already ran are not repeated. The outcome is put in the chat like any reply.
* Declined: the task is cancelled and the chat says nothing was done.
* Expired (nobody answered in time): the same for a task that would otherwise wait for ever. The chat is told only
  if the expiry was recent; one found long afterwards (when the app starts, say) is only tidied up.

It all happens in the background: the HTTP request that recorded the answer returns at once, and the result
reaches the UI the way every other reply does (RESPONSE_START / TEXT_DELTA / RESPONSE_COMPLETE over the event
bus), so the screen needs no new message type.

A task that ends here never reaches the AgentLoop's own closing events, so the screen would go on showing it as
running (the "Running, step 1 of 1" card and the busy orb). Declining and expiring therefore send AGENT_CANCELLED,
which the UI already understands.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from mj.agent.events import emit_agent_event
from mj.agent.llm_turn import ChatContext, LLMTurnRunner, history_for_model
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.policy import AgentPolicyConfig
from mj.agent.task_store import StoredTaskUnreadableError, cancel_task, load_task
from mj.confirmation.models import ConfirmationItem
from mj.core.config import Settings, get_settings
from mj.domain.enums import ConfirmationStatus, TaskStatus, TaskStepStatus
from mj.domain.task import Task
from mj.execution.events import emit_execution_event
from mj.execution.models import ExecutionContext

logger = logging.getLogger("mj.agent.confirmation_flow")

RunTaskWithApprovals = Callable[
    [Task, AgentState, ExecutionContext, dict[str, ConfirmationItem]], Awaitable[AgentResult]
]
"""The controller's AgentLoop, taking the approvals to honour."""

_STILL_WAITING = frozenset(
    {
        TaskStatus.AWAITING_CONFIRMATION.value,
        TaskStatus.RUNNING.value,  # tasks saved before waiting had a status of its own
        TaskStatus.PAUSED.value,
        TaskStatus.INTERRUPTED.value,
    }
)
"""Stored task statuses in which the task can still be waiting for the user's answer."""

RECENT_EXPIRY = timedelta(minutes=15)
"""An expiry this recent is worth telling the user about; an older one is only cleaned up, quietly."""


def _expired_recently(item: ConfirmationItem) -> bool:
    """Whether the confirmation ran out of time only a little while ago. No expiry on record counts as recent."""
    if item.expires_at is None:
        return True
    zoned = item.expires_at if item.expires_at.tzinfo else item.expires_at.replace(tzinfo=UTC)
    return datetime.now(UTC) - zoned <= RECENT_EXPIRY


class ConfirmationFlow:
    """Acts on the user's answer to a confirmation."""

    def __init__(
        self,
        *,
        run_task: RunTaskWithApprovals,
        runner: LLMTurnRunner,
        config: AgentPolicyConfig,
        settings_factory: Callable[[], Settings] = get_settings,
    ) -> None:
        self._run_task = run_task
        self._runner = runner
        self._config = config
        self._settings_factory = settings_factory
        self._jobs: set[asyncio.Task[AgentResult | None]] = set()
        self._settling: set[str] = set()

    # ----------------------------------------------------------------- entry points

    def schedule(
        self, item: ConfirmationItem, settings: Settings | None = None, *, announce: bool | None = None
    ) -> None:
        """Handle the answer in the background, so the request that recorded it can return at once."""
        job = asyncio.ensure_future(self.settle(item, settings, announce=announce))
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    async def settle(
        self, item: ConfirmationItem, settings: Settings | None = None, *, announce: bool | None = None
    ) -> AgentResult | None:
        """Do what the answer means. Never raises: this runs with nobody waiting for it.

        A second answer for the same confirmation while the first is still being handled (a double click) does
        nothing, so an approved action cannot run twice. `announce` is only about an expiry: whether to say so in
        the chat. Left out, it is said only when the expiry was recent; someone who tries to approve late is always
        told (the route passes True).
        """
        key = item.confirmation_id
        if key in self._settling:
            return None
        self._settling.add(key)
        try:
            resolved = settings or self._settings_factory()
            if item.status == ConfirmationStatus.APPROVED:
                return await self._run_approved(item, resolved)
            if item.status == ConfirmationStatus.REJECTED:
                await self._drop_declined(item, resolved)
            elif item.status == ConfirmationStatus.EXPIRED:
                await self._drop_unanswered(item, resolved, announce)
            return None
        except Exception:
            logger.exception("Could not act on the answer to confirmation %s", key)
            return None
        finally:
            self._settling.discard(key)

    # ---------------------------------------------------------------------- approved

    async def _run_approved(self, item: ConfirmationItem, settings: Settings) -> AgentResult | None:
        if not item.task_id or not item.step_id:
            return None  # a confirmation that was never attached to a task has nothing to continue

        loaded = await self._load(item.task_id)
        if loaded is None:
            logger.info(
                "Confirmation %s was approved but task %s is not stored; nothing to continue",
                item.confirmation_id,
                item.task_id,
            )
            return None
        task, stored_status = loaded

        step = next((s for s in task.steps if s.step_id == item.step_id), None)
        if step is None or step.tool_call is None:
            return None
        if stored_status == TaskStatus.COMPLETED.value or step.status == TaskStepStatus.COMPLETED:
            return None  # already done, say by an earlier answer or another route

        if stored_status not in _STILL_WAITING:
            # Cancelled or stopped from elsewhere while the question was open. Running it now would do
            # something the user has since undone, so say so instead.
            await self._reply(
                task,
                None,
                ["The action was already cancelled or stopped, so approving it did nothing"],
                settings,
                actions=[],
            )
            return None

        pending = [s for s in task.steps if s.status != TaskStepStatus.COMPLETED]
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        request_id = f"resume-{item.confirmation_id}"
        state = AgentState(
            agent_run_id=run_id,
            request_id=request_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            task_id=task.task_id,
            user_request=task.user_request,
            status=AgentStatus.EXECUTING,
        )
        context = ExecutionContext(
            request_id=request_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            task_id=task.task_id,
        )
        await emit_agent_event(
            "AGENT_RESUMED",
            {
                "agent_run_id": run_id,
                "task_id": task.task_id,
                "remaining_steps": len(pending),
                "confirmation_id": item.confirmation_id,
            },
        )

        try:
            result = await asyncio.wait_for(
                self._run_task(task, state, context, {item.step_id: item}),
                timeout=self._config.AGENT_RUN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            summary = f"Timed out after {self._config.AGENT_RUN_TIMEOUT_SECONDS:.0f} seconds."
            await emit_agent_event("AGENT_FAILED", {"agent_run_id": run_id, "task_id": task.task_id, "error": summary})
            result = AgentResult(
                status=AgentStatus.FAILED, task_id=task.task_id, summary=summary, error="AGENT_TIMEOUT"
            )

        if result.status == AgentStatus.WAITING_CONFIRMATION:
            return result  # a later step asked its own question; that question is what the user needs to see

        await self._reply(task, result, [], settings, actions=self._runner.describe_actions(pending, result))
        return result

    # ----------------------------------------------------------------------- declined

    async def _drop_declined(self, item: ConfirmationItem, settings: Settings) -> None:
        if not item.task_id:
            return
        loaded = await self._load(item.task_id)
        if loaded is not None and loaded[1] not in _STILL_WAITING:
            return  # it had already finished or been cancelled: nothing to undo, and nothing new to tell the user
        await cancel_task(item.task_id, reason="You declined this action.")
        if loaded is None:
            return
        task, _ = loaded
        await self._tell_the_screen_it_is_over(task, item.step_id, "declined")
        step = next((s for s in task.steps if s.step_id == item.step_id), None)
        what = f" ({step.description})" if step is not None else ""
        await self._reply(task, None, [f"You declined this, so it was not done{what}"], settings, actions=[])

    # ------------------------------------------------------------------------ expired

    async def _drop_unanswered(self, item: ConfirmationItem, settings: Settings, announce: bool | None) -> None:
        """Nobody answered in time: cancel the task that was waiting, and say so if it is fresh news."""
        if not item.task_id:
            return
        loaded = await self._load(item.task_id)
        if loaded is None:
            return
        task, stored_status = loaded
        if stored_status not in _STILL_WAITING:
            return  # already finished, cancelled by the user, or approved elsewhere: nothing waits any more
        if await self._has_another_open_question(item):
            return  # the task asked again and that newer question is still open: an old one lapsing changes nothing
        await cancel_task(item.task_id, reason="Nobody answered in time, so it was not done.")
        await self._tell_the_screen_it_is_over(task, item.step_id, "expired")
        if announce if announce is not None else _expired_recently(item):
            step = next((s for s in task.steps if s.step_id == item.step_id), None)
            what = f" ({step.description})" if step is not None else ""
            await self._reply(task, None, [f"Nobody answered in time, so it was not done{what}"], settings, actions=[])

    async def _has_another_open_question(self, item: ConfirmationItem) -> bool:
        """Whether the task is also waiting on a different confirmation that can still be answered.

        Every step that needs confirmation raises a new one, so a task that was resumed or retried can have an
        older question lapse while it is legitimately waiting on a newer one. Cancelling it then would kill work
        the user is about to approve. If the lookup fails, the task is treated as having none: a task left
        waiting for ever is the worse fault.
        """
        try:
            from mj.confirmation.service import ConfirmationService
            from mj.persistence.database import get_db_manager

            async with get_db_manager().session() as db:
                open_ones = await ConfirmationService(db).list_pending_confirmations(task_id=item.task_id)
        except Exception:
            logger.warning("Could not look for other open questions of task %s", item.task_id, exc_info=True)
            return False
        return any(other.confirmation_id != item.confirmation_id for other in open_ones)

    @staticmethod
    async def _tell_the_screen_it_is_over(task: Task, step_id: str | None, reason: str) -> None:
        """The task ends here, outside the loop, so the loop's own closing event never comes: send the one the UI clears on."""
        await emit_agent_event("AGENT_CANCELLED", {"task_id": task.task_id, "step_id": step_id, "reason": reason})

    # ------------------------------------------------------------------------ replying

    async def _load(self, task_id: str) -> tuple[Task, str] | None:
        try:
            return await load_task(task_id)
        except StoredTaskUnreadableError:
            logger.warning("Task %s is stored but unreadable; not continuing it", task_id)
            return None

    async def _chat_context(self, conversation_id: str | None, settings: Settings) -> ChatContext:
        """The conversation as the model should read it, for wording a reply."""
        if not conversation_id:
            return ChatContext()
        try:
            from mj.persistence.database import get_db_manager
            from mj.persistence.service import PersistenceService
            from mj.preferences import load_preferences

            async with get_db_manager().session() as db:
                rows = await PersistenceService(db).get_recent_conversation_history(
                    conversation_id=conversation_id, limit=settings.AI_HISTORY_LIMIT
                )
                preferences = await load_preferences(db)
            history, actions = history_for_model(rows)
            return ChatContext(history=history, preferences=preferences, recent_actions=actions)
        except Exception:
            logger.warning("Could not read the conversation to word a reply", exc_info=True)
            return ChatContext()

    async def _reply(
        self,
        task: Task,
        result: AgentResult | None,
        problems: list[str],
        settings: Settings,
        *,
        actions: list[str],
    ) -> None:
        """Tell the user how it went, in the chat."""
        if result is not None and result.status not in (AgentStatus.COMPLETED, AgentStatus.FAILED):
            text = self._runner.describe_stopped(result)  # a block or a cancel: the engine's own wording
        else:
            chat = await self._chat_context(task.conversation_id, settings)
            text = await self._runner.word_outcome(task, result, problems, settings=settings, chat=chat)
        await self._say(task, text, actions)

    async def _say(self, task: Task, text: str, actions: list[str]) -> None:
        """Put a message in the chat: on screen through the event bus, and in the saved conversation."""
        request_id = f"resume-{uuid.uuid4().hex[:8]}"
        await emit_execution_event({"type": "RESPONSE_START", "request_id": request_id})
        await emit_execution_event({"type": "TEXT_DELTA", "request_id": request_id, "content": text})
        await emit_execution_event({"type": "RESPONSE_COMPLETE", "request_id": request_id, "truncated": False})

        if not task.conversation_id:
            return
        try:
            from mj.context import get_context_manager
            from mj.persistence.database import get_db_manager
            from mj.persistence.service import PersistenceService
            from mj.working_context import get_working_context_manager

            async with get_db_manager().session() as db:
                await PersistenceService(db).append_message(
                    conversation_id=task.conversation_id,
                    role="assistant",
                    content=text,
                    id=f"asst-{request_id}",
                    metadata_json={"actions": actions} if actions else None,
                )
            get_context_manager().record_assistant_turn(session_id=task.session_id, assistant_text=text)
            get_working_context_manager().record_assistant_response(session_id=task.session_id, assistant_text=text)
        except Exception:
            logger.warning("Could not save the reply about task %s", task.task_id, exc_info=True)
