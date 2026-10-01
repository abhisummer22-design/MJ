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

Two faults lived in what these three have in common - a message raised with no connection to whatever the user is
asking now - and both are fixed here rather than in the prompt:

* An expiry is worded by the engine, never by the model. The model read the report ("NOT RUN", "nobody answered in
  time") under a turn that still ended in the user's own request for the action, and duly answered the message the
  report was built from: "kyunki aapne confirm nahi kiya", a refusal the user never gave. Nobody declined anything;
  a timer ran out. There is no prompt wording that makes an attribution impossible, so the model is not asked: see
  `_expired_notice`.
* A run that exceeds `AGENT_RUN_TIMEOUT_SECONDS` is worded by the engine too, for the same reason: the limit is
  MJ's own, and the model given the same report of NOT RUN steps would explain the silence as the user being slow
  or silent. A timeout is not anybody's decision and is not anybody's fault. See `_timeout_notice`.
* A reply that finds a turn already streaming waits for the chat to be free (`_say`). It used to push its own
  RESPONSE_START with a `resume-...` request id, which the UI takes as the start of the answer it is showing: the
  notice appeared in the middle of an unrelated exchange.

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
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

from mj.agent.events import emit_agent_event
from mj.agent.llm_turn import ChatContext, LLMTurnRunner, history_for_model
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.policy import AgentPolicyConfig
from mj.agent.task_store import StoredTaskUnreadableError, cancel_task, load_task
from mj.confirmation.models import ConfirmationItem
from mj.core.config import Settings, get_settings
from mj.domain.enums import ConfirmationStatus, TaskStatus, TaskStepStatus
from mj.domain.task import Task, TaskStep
from mj.execution.events import emit_execution_event
from mj.execution.models import ExecutionContext

logger = logging.getLogger("mj.agent.confirmation_flow")

RunTaskWithApprovals = Callable[
    [Task, AgentState, ExecutionContext, dict[str, ConfirmationItem]], Awaitable[AgentResult]
]
"""The controller's AgentLoop, taking the approvals to honour."""

IsBusy = Callable[[str], bool]
"""Whether a chat turn is streaming for that session right now. Left out, nobody ever is."""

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

NOTICE_GRACE_SECONDS = 30.0
"""How long a reply waits for a streaming turn to finish before it gives up on reaching the screen.

Longer than any ordinary answer, and no longer than the run timeout behind it, so a slow turn still gets its
reply and a wedged one cannot hold the notice for ever."""

NOTICE_POLL_SECONDS = 0.25
"""How often a waiting reply checks whether the chat has become free."""

VOICE_MARKER = "[voice]"
"""What a request started by voice is prefixed with. It is MJ's marker, not the user's words, so it is not quoted."""


def _request_in_one_line(request: str, limit: int = 80) -> str:
    """The user's own words for the request, short enough to be read as a label on a message about it."""
    said = " ".join(request.split())
    if said.startswith(VOICE_MARKER):
        said = said[len(VOICE_MARKER) :].strip()
    return said if len(said) <= limit else said[: limit - 1].rstrip() + "…"


def _expired_notice(task: Task, step: TaskStep | None) -> str:
    """What is said about a confirmation nobody answered, in the engine's own words.

    A timeout is not a decision, and the wording must not let anyone read it as one: the model was asked to
    word this and answered "kyunki aapne confirm nahi kiya" - the user declining an action they had not
    declined, over a timer they had never seen. So there is no model in this path at all, and the message says
    plainly that the question ran out before it was answered and that nothing was declined.

    It is also a message about one particular request, arriving whenever the sweep happened to reach it, so it
    names the request in the user's own words. Someone who has moved on to a different question can then see at
    once that this is not the answer to it (see `_say`, which is what used to put it mid-exchange).
    """
    said = _request_in_one_line(task.user_request)
    what = f" ({step.description})" if step is not None else ""
    return (
        f"Background update about an earlier request ({said}). "
        f"Nobody answered in time, so it was not done{what}. "
        "The confirmation ran out before anyone answered it, so nothing was declined or refused. "
        "Ask me again whenever and I will put the question to you once more."
    )


def _timeout_notice(task: Task, step: TaskStep | None, seconds: float, done: list[TaskStep]) -> str:
    """What is said when an approved run takes longer than MJ's own limit allows.

    The same fault as an expiry, one step further along, and fixed the same way: the run hit a limit the engine
    set for itself, so no model is asked what to make of it. Given a report of `NOT RUN` steps against a request
    that was still live, the model duly answers that request - and "I stopped because you took too long" is as
    untrue as "you did not confirm" was for a timer, and it blames the user for MJ's own arithmetic.

    So the engine says what it knows: it was MJ's time limit, it names how far the run got, and it makes no claim
    about the user at all. As with an expiry, this is English whatever the user writes in - a Hinglish user gets
    an English notice, which is the lesser fault next to being told a timeout was their doing.
    """
    said = _request_in_one_line(task.user_request)
    what = f" ({step.description})" if step is not None else ""
    if done:
        progress = "It got as far as " + "; ".join(s.description for s in done) + ", and the rest did not finish."
    else:
        progress = "Nothing was done: the run was stopped before its first action finished."
    return (
        f"Background update about an earlier request ({said}). "
        f"MJ's own limit of {seconds:g} seconds for a single run ran out{what}, so I stopped the run there. "
        f"{progress} "
        "That was MJ's limit, not anything to do with you: nothing you said, or did not say, caused it, and "
        "nothing was declined or refused. "
        "Ask me again whenever and I will put the question to you once more."
    )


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
        is_busy: IsBusy | None = None,
    ) -> None:
        self._run_task = run_task
        self._runner = runner
        self._config = config
        self._settings_factory = settings_factory
        self._is_busy = is_busy or (lambda session_id: False)
        self._jobs: set[asyncio.Task[Any]] = set()
        self._settling: set[str] = set()

    # ----------------------------------------------------------------- entry points

    def _schedule(self, job: Coroutine[Any, Any, Any]) -> None:
        """Keep a reference to background work so it is not collected half-done, and nobody waits for it here."""
        started = asyncio.ensure_future(job)
        self._jobs.add(started)
        started.add_done_callback(self._jobs.discard)

    def schedule(
        self, item: ConfirmationItem, settings: Settings | None = None, *, announce: bool | None = None
    ) -> None:
        """Handle the answer in the background, so the request that recorded it can return at once."""
        self._schedule(self.settle(item, settings, announce=announce))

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

        timed_out = False
        try:
            result = await asyncio.wait_for(
                self._run_task(task, state, context, {item.step_id: item}),
                timeout=self._config.AGENT_RUN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            timed_out = True
            summary = f"Timed out after {self._config.AGENT_RUN_TIMEOUT_SECONDS:.0f} seconds."
            await emit_agent_event("AGENT_FAILED", {"agent_run_id": run_id, "task_id": task.task_id, "error": summary})
            result = AgentResult(
                status=AgentStatus.FAILED, task_id=task.task_id, summary=summary, error="AGENT_TIMEOUT"
            )

        if result.status == AgentStatus.WAITING_CONFIRMATION:
            return result  # a later step asked its own question; that question is what the user needs to see

        if timed_out:
            # `notice`, not `problems`: a limit MJ set for itself is not something the user is answerable for, and
            # the model has no way to word that truthfully - it reads the NOT RUN steps against a request that is
            # still live and invents a reason, blaming the user for MJ's own timer. See `_timeout_notice`.
            await self._reply(
                task,
                result,
                [],
                settings,
                actions=self._runner.describe_actions(pending, result),
                notice=_timeout_notice(
                    task,
                    step,
                    self._config.AGENT_RUN_TIMEOUT_SECONDS,
                    [s for s in task.steps if s.status == TaskStepStatus.COMPLETED],
                ),
            )
            return result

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
            # `notice`, not `problems`: the model has no business deciding whose fault a timeout was.
            await self._reply(task, None, [], settings, actions=[], notice=_expired_notice(task, step))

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
        notice: str | None = None,
    ) -> None:
        """Tell the user how it went, in the chat.

        `notice` is the engine's own wording for something the user must not be able to misread, and it goes out
        exactly as given. An expiry worded by the model came back as "you did not confirm" - the user refusing an
        action they never refused, over a timer they never saw - and no prompt makes that impossible, so the model
        is not asked. Only a result it can put into words truthfully is left to it.
        """
        if notice is not None:
            text = notice
        elif result is not None and result.status not in (AgentStatus.COMPLETED, AgentStatus.FAILED):
            text = self._runner.describe_stopped(result)  # a block or a cancel: the engine's own wording
        else:
            chat = await self._chat_context(task.conversation_id, settings)
            text = await self._runner.word_outcome(task, result, problems, settings=settings, chat=chat)
        await self._say(task, text, actions)

    async def _say(self, task: Task, text: str, actions: list[str]) -> None:
        """Put a message in the chat: on screen through the event bus, and in the saved conversation.

        These replies are raised by a timer or by a click on a window, with no connection to whatever the user
        is asking at the time, and the screen takes a RESPONSE_START as the beginning of the answer it is
        showing. So one that arrives while a turn is streaming would put its words inside that turn's answer: an
        expiry was announced in the middle of an unrelated question, under a request id of its own, and read as
        the answer to it. A reply that finds the chat busy waits for it to be free, in the background (the sweep
        that started it is not held up), and after `NOTICE_GRACE_SECONDS` is still saved but no longer shown.
        """
        request_id = f"resume-{uuid.uuid4().hex[:8]}"
        if self._is_busy(task.session_id):
            self._schedule(self._say_when_the_chat_is_free(task, request_id, text, actions))
            return
        await self._put_it_in_the_chat(task, request_id, text, actions)

    async def _say_when_the_chat_is_free(self, task: Task, request_id: str, text: str, actions: list[str]) -> None:
        """Deliver a reply that had to wait its turn, once the turn it would have interrupted is over."""
        waited = 0.0
        while self._is_busy(task.session_id) and waited < NOTICE_GRACE_SECONDS:
            await asyncio.sleep(NOTICE_POLL_SECONDS)
            waited += NOTICE_POLL_SECONDS
        if self._is_busy(task.session_id):
            logger.info(
                "A turn was still streaming %.0fs later, so the reply about task %s is saved but not shown.",
                waited,
                task.task_id,
            )
            await self._save(task, request_id, text, actions)
            return
        await self._put_it_in_the_chat(task, request_id, text, actions)

    async def _put_it_in_the_chat(self, task: Task, request_id: str, text: str, actions: list[str]) -> None:
        await emit_execution_event({"type": "RESPONSE_START", "request_id": request_id})
        await emit_execution_event({"type": "TEXT_DELTA", "request_id": request_id, "content": text})
        await emit_execution_event({"type": "RESPONSE_COMPLETE", "request_id": request_id, "truncated": False})
        await self._save(task, request_id, text, actions)

    async def _save(self, task: Task, request_id: str, text: str, actions: list[str]) -> None:
        """Record the reply in the conversation, whether or not it reached the screen."""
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
