"""AgentController coordinating the complete Phase 1 intelligence, routing, and execution pipeline."""

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from mj.agent.confirmation_flow import ConfirmationFlow
from mj.agent.errors import DuplicateRunError
from mj.agent.events import emit_agent_event
from mj.agent.llm_turn import ChatContext, LLMTurn, LLMTurnRunner
from mj.agent.loop import AgentLoop
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.planner import PlannedStep, TaskPlanner
from mj.agent.policy import AgentPolicyConfig
from mj.agent.task_store import (
    RESUMABLE_STATUSES,
    StoredTaskUnreadableError,
    load_task,
    remaining_steps,
    reset_task_for_retry,
    save_task,
)
from mj.agent.task_store import (
    cancel_task as store_cancel_task,
)
from mj.confirmation.models import ConfirmationItem
from mj.context import ContextManager
from mj.core.config import Settings, get_settings
from mj.decision.models import RouteType, TargetCapability
from mj.decision.router import DecisionRouter
from mj.domain.enums import DecisionType, TaskStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
from mj.entities import EntityService
from mj.entities.models import EntityType
from mj.execution.dispatcher import ToolDispatcher
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.memory.manager import MemoryManager
from mj.nlp.command_matcher import is_clear_chat_command
from mj.nlp.request_guard import NOT_A_REQUEST_REPLY, is_meaningful_request
from mj.nlp.service import NLPService
from mj.reasoning.engine import ReasoningEngine
from mj.reasoning.models import ReasoningInput
from mj.recovery.engine import RecoveryEngine
from mj.security.evaluator import PermissionEngine
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.tools.web.browser.goal_planner import BrowserGoalPlanner
from mj.tools.web.browser.planner_models import PlanStatus
from mj.verification.engine import VerificationEngine
from mj.working_context import WorkingContextManager

logger = logging.getLogger("mj.agent.controller")

@dataclass(frozen=True)
class _AppCommand:
    """The shape of a command that acts on an application, in both word orders MJ hears.

    `head` is a verb a command puts *first* ("open Word", "launch chrome"); `tail` is a phrase it puts
    *last* ("chrome kholo", "notepad band karo"). English is verb-first and Hinglish is verb-final, and
    a router that only knew one of them would have to be taught the other as a special case each time.
    """

    head: frozenset[str]
    tail: tuple[str, ...]


_LAUNCH_COMMAND = _AppCommand(
    head=frozenset({"open", "launch", "start", "run"}),
    tail=(
        "kholo",
        "khol do",
        "khol de",
        "chalu karo",
        "chalu kardo",
        "chala do",
        "chalao",
        # "notepad open karo" is the same command as "open notepad" with the English verb moved to the
        # end, which is what "notepad open karo" is. It used to work only because "open" happened to
        # appear somewhere in the sentence, so reading the verb's position correctly means spelling
        # out the suffixed form rather than losing it.
        "open karo",
        "open kardo",
        "launch karo",
        "start karo",
        "run karo",
    ),
)
"""Words that actually ask for an application to be started."""

_CLOSE_COMMAND = _AppCommand(
    head=frozenset({"close", "quit", "exit"}),
    tail=("band karo", "band kar do", "bandh karo", "bandh kar do", "band kar", "bandh kar", "band karo"),
)
"""Words that ask for an application to be closed - the opposite of the above."""

_FILLER_TOKENS = frozenset(
    {"please", "pls", "kindly", "hey", "hi", "hello", "mj", "ok", "okay", "now", "just"}
)
"""Words that carry no intent, dropped before a message is read as a command.

Closed class on purpose: this is a shape test, not a vocabulary of phrasings, so it does not need a new
entry every time a user is polite in a new way - an unrecognised word simply keeps the message from
looking like a bare command, which is the safe direction for a message that opens programs.
"""

_HEAD_PREAMBLES = (("can", "you"), ("could", "you"), ("would", "you"), ("will", "you"))
"""Politeness a command can be wrapped in without ceasing to be one: "can you open word"."""

_PUNCTUATION = ".,!?;:'\"`()[]{}<>*_-/\\"


def _words(text: str) -> list[str]:
    """The message as lower-case word tokens, punctuation removed."""
    return text.lower().translate(str.maketrans({c: " " for c in _PUNCTUATION})).split()


def _named_application(resolved_req: Any) -> tuple[str, frozenset[str]]:
    """The application the user named, and every token any of its entities were spelled with.

    Typed on purpose. `_first_entity` returns the first entity of *any* kind, so a message naming a
    file handed the launcher a filename: "Open C:\\Users\\me\\gym-membership.txt" resolved an
    application called "gym-membership.txt" and then failed to find it in the catalogue, and
    "Downloads kholo" tried to launch a program called "Downloads". Only an APPLICATION entity can be
    the object of an application command.

    Both the canonical name and the matched text are collected, because they are not the same tokens.
    "cmd" normalises to "Command Prompt", so comparing the message against the name alone would stop
    `cmd` from counting as naming anything; and "google chrome" yields an entity for "chrome" and
    another for "google chrome", so either spelling has to be recognised.
    """
    name = ""
    spellings: set[str] = set()
    for entity in getattr(resolved_req, "entities", None) or []:
        if getattr(entity, "entity_type", None) != EntityType.APPLICATION:
            continue
        value = str(getattr(entity, "normalized_value", "") or "")
        if value and not name:
            name = value
        for part in (value, getattr(entity, "source_text", "") or ""):
            spellings.update(token for token in _words(str(part)) if token not in _FILLER_TOKENS)
    return name, frozenset(spellings)


def _ends_with_phrase(tokens: list[str], phrase: str) -> bool:
    """Whether `tokens` end with `phrase` as whole words.

    `"band karo" in "notepad band karo"` is the test this replaces, and it also fires on "notepad band
    karona". Ending on the phrase is what makes a message the command rather than a mention of one.
    """
    words = phrase.split()
    if len(tokens) < len(words):
        return False
    return tokens[-len(words) :] == words


def _is_bare_application_name(text: str, spellings: frozenset[str]) -> bool:
    """Whether the message is nothing but the application's name, politely.

    "chrome", "cmd", "notepad please", "google chrome" - a message with no other content is a request
    to open what it names, which is how this router has always treated it and what
    `test_a_bare_app_name_still_launches` pins. "how many words are in this document" mentions an app
    and asks something else; this is the whole difference between the two.
    """
    if not spellings:
        return False
    said = [token for token in _words(text) if token not in _FILLER_TOKENS]
    return bool(said) and all(token in spellings for token in said)


def _application_command(text: str, resolved_req: Any, command: _AppCommand) -> str:
    """The application `text` commands, or "" when it only mentions one.

    One predicate for the whole cascade, because the two ways this used to go wrong were two separate
    substring tests - the verb anywhere in the sentence, and the alias anywhere in the sentence - and
    each hid the other's failure:

    * `any(verb in text.lower() ...)` read "refuse to **open** the csv" as a request to open something,
      because "open" is a substring of the sentence rather than a word commanding its object.
    * `target_capability == APPLICATION_CONTROL` is where every unmatched sentence ends up
      (`resolve_system_target_capability` defaults to it), so a sentence that merely *mentions* Word,
      Excel, Terminal or PowerShell tried to launch or close it. That is how "how many words are in
      this document" became a request to launch Microsoft Word, and "how do I close a Terminal tab
      permanently?" became a request to close the user's terminal.

    So: the verb must be a whole word in command position - first for English ("open Word"), last for
    the verb-final Hinglish forms ("chrome kholo") - and the object must be an APPLICATION entity. A
    question, a filename and a quoted phrase are none of those things.
    """
    name, spellings = _named_application(resolved_req)
    if not name:
        return ""
    tokens = _words(text)
    if not tokens or not spellings:
        return ""
    if not any(token in spellings for token in tokens):
        return ""

    index = 0
    while index < len(tokens) - 1 and tokens[index] in _FILLER_TOKENS:
        index += 1
    for preamble in _HEAD_PREAMBLES:
        if tuple(tokens[index : index + len(preamble)]) == preamble:
            index += len(preamble)
            while index < len(tokens) - 1 and tokens[index] in _FILLER_TOKENS:
                index += 1
            break
    if index < len(tokens) - 1 and tokens[index] in command.head:
        return name

    if any(_ends_with_phrase(tokens, phrase) for phrase in command.tail):
        return name
    return ""


def _first_entity(resolved_req: Any, default: str = "") -> str:
    """First named entity the resolver extracted, or `default` when it found none."""
    if resolved_req and getattr(resolved_req, "entities", None):
        for entity in resolved_req.entities:
            if entity.normalized_value:
                return str(entity.normalized_value)
    return default


class AgentController:
    """Master controller connecting NLP, Context, Entities, Memory, Reasoning, Routing, and Execution."""

    def __init__(
        self,
        nlp_service: NLPService | None = None,
        context_manager: ContextManager | None = None,
        working_context_manager: WorkingContextManager | None = None,
        entity_service: EntityService | None = None,
        memory_manager: MemoryManager | None = None,
        reasoning_engine: ReasoningEngine | None = None,
        decision_router: DecisionRouter | None = None,
        permission_engine: PermissionEngine | None = None,
        orchestrator: ActionOrchestrator | None = None,
        verification_engine: VerificationEngine | None = None,
        recovery_engine: RecoveryEngine | None = None,
        tool_registry: ToolRegistry | None = None,
        browser_planner: BrowserGoalPlanner | None = None,
        task_planner: TaskPlanner | None = None,
        policy_config: AgentPolicyConfig | None = None,
        llm_turn_runner: LLMTurnRunner | None = None,
    ) -> None:
        self.tool_registry = tool_registry or get_default_tool_registry()
        self.nlp_service = nlp_service or NLPService()
        self.context_manager = context_manager or ContextManager()
        self.working_context_manager = working_context_manager or WorkingContextManager()
        self.entity_service = entity_service or EntityService()
        self.memory_manager = memory_manager or MemoryManager()
        self.reasoning_engine = reasoning_engine or ReasoningEngine()
        self.decision_router = decision_router or DecisionRouter()
        self.permission_engine = permission_engine or PermissionEngine()
        self.verification_engine = verification_engine or VerificationEngine()
        self.recovery_engine = recovery_engine or RecoveryEngine(registry=self.tool_registry)
        self.browser_planner = browser_planner or BrowserGoalPlanner(registry=self.tool_registry)
        self.task_planner = task_planner or TaskPlanner(
            tool_registry=self.tool_registry,
            resolve_fn=self._resolve_tool_and_args,
        )
        self.orchestrator = orchestrator or ActionOrchestrator(
            dispatcher=ToolDispatcher(registry=self.tool_registry),
            permission_engine=self.permission_engine,
            registry=self.tool_registry,
        )
        self.config = policy_config or AgentPolicyConfig()
        self.loop = AgentLoop(
            orchestrator=self.orchestrator,
            permission_engine=self.permission_engine,
            verification_engine=self.verification_engine,
            recovery_engine=self.recovery_engine,
            policy_config=self.config,
            task_saver=save_task,
        )
        self._active_sessions: set[str] = set()
        self.llm_turns = llm_turn_runner or LLMTurnRunner(
            tool_registry=self.tool_registry,
            # Both looked up on each call rather than bound now, so a replaced `loop.run_task` or
            # `_provider_for` (a test double, say) is honoured.
            provider_factory=lambda settings: self._provider_for(settings),
            settings_factory=get_settings,
            build_task=self._build_task,
            run_task=lambda task, state, context: self.loop.run_task(task, state, context),
            active_sessions=self._active_sessions,
            run_timeout=self.config.AGENT_RUN_TIMEOUT_SECONDS,
        )
        self.confirmations = ConfirmationFlow(
            run_task=lambda task, state, context, approvals: self.loop.run_task(
                task, state, context, approvals=approvals
            ),
            runner=self.llm_turns,
            config=self.config,
            settings_factory=get_settings,
            is_busy=self.is_busy,
        )

    def is_busy(self, session_id: str) -> bool:
        """Whether a chat turn is streaming for this session right now.

        Both paths that can hold a turn keep the session in `_active_sessions` for as long as they do: a
        keyword-routed run for the whole run, a model turn until its stream is closed. A reply with no
        connection to the current exchange (a confirmation that expired, say) uses this to wait its turn
        rather than land inside the answer being written.
        """
        return session_id in self._active_sessions

    def schedule_confirmation_outcome(
        self, item: ConfirmationItem, settings: Settings | None = None, *, announce: bool | None = None
    ) -> None:
        """Act on the user's answer to a confirmation, in the background: run what was approved, drop what was declined.

        Without this an approved action was never carried out: approving only marked the row. A confirmation that
        ran out of time is dropped the same way; `announce` says whether to tell the chat (see `ConfirmationFlow.settle`).
        """
        self.confirmations.schedule(item, settings, announce=announce)

    async def settle_confirmation(
        self, item: ConfirmationItem, settings: Settings | None = None, *, announce: bool | None = None
    ) -> AgentResult | None:
        """`schedule_confirmation_outcome`, but waited for, returning the result of the continued task if it ran."""
        return await self.confirmations.settle(item, settings, announce=announce)

    @staticmethod
    def _provider_for(settings: Settings) -> Any:
        """The AI provider chain for these settings, built fresh so a key or order changed in Settings applies."""
        from mj.ai import get_ai_provider

        return get_ai_provider(settings)

    def _build_task(
        self,
        planned_steps: list[PlannedStep],
        *,
        user_input: str,
        session_id: str,
        conversation_id: str | None,
        task_id: str | None = None,
    ) -> Task:
        """Assemble the Task the AgentLoop runs for a list of planned steps."""
        task_id = task_id or f"task_{uuid.uuid4().hex[:8]}"
        steps: list[TaskStep] = []
        for index, planned in enumerate(planned_steps):
            step_id = f"step_{index + 1}"
            steps.append(
                TaskStep(
                    step_id=step_id,
                    task_id=task_id,
                    sequence=index,
                    description=planned.description,
                    tool_call=ToolCall(
                        call_id=f"call_{uuid.uuid4().hex[:8]}",
                        tool_name=planned.tool_name,
                        arguments=planned.arguments,
                        task_id=task_id,
                        step_id=step_id,
                    ),
                )
            )
        return Task(
            task_id=task_id,
            user_request=user_input,
            session_id=session_id,
            conversation_id=conversation_id,
            steps=steps,
        )

    async def open_llm_turn(
        self,
        user_input: str,
        *,
        session_id: str = "default-session",
        request_id: str | None = None,
        conversation_id: str | None = None,
        chat: ChatContext | None = None,
        settings: Settings | None = None,
    ) -> LLMTurn | None:
        """Start a chat turn in which the AI model picks the PC tools to run, or None to use keyword routing.

        None means the model path is off or unavailable for this message (see `LLMTurnRunner.open`); the
        caller then goes through `handle_user_request`, which needs no model to route a command.
        """
        return await self.llm_turns.open(
            user_input,
            session_id=session_id,
            request_id=request_id or f"req_{uuid.uuid4().hex[:8]}",
            conversation_id=conversation_id,
            chat=chat,
            settings=settings,
        )

    async def resume_task(self, task_id: str, request_id: str | None = None) -> AgentResult:
        """Continue a paused or interrupted task from where it stopped.

        Steps already recorded as COMPLETED are skipped by AgentLoop, so this performs
        only the work that never happened.
        """
        try:
            loaded = await load_task(task_id)
        except StoredTaskUnreadableError as err:
            return AgentResult(
                status=AgentStatus.FAILED,
                task_id=task_id,
                summary=str(err),
                error="TASK_UNREADABLE",
            )
        if loaded is None:
            return AgentResult(
                status=AgentStatus.FAILED,
                task_id=task_id,
                summary=f"No stored task found with id '{task_id}'.",
                error="TASK_NOT_FOUND",
            )

        task, status = loaded
        if status not in RESUMABLE_STATUSES:
            return AgentResult(
                status=AgentStatus.FAILED,
                task_id=task_id,
                summary=f"Task '{task_id}' is {status} and cannot be resumed.",
                error="TASK_NOT_RESUMABLE",
            )

        pending = remaining_steps(task)
        if pending == 0:
            await save_task(task, TaskStatus.COMPLETED, summary="All steps were already completed.")
            return AgentResult(
                status=AgentStatus.COMPLETED,
                task_id=task_id,
                summary="All steps were already completed.",
            )

        run_id = f"run_{uuid.uuid4().hex[:8]}"
        req_id = request_id or f"req_{uuid.uuid4().hex[:8]}"
        state = AgentState(
            agent_run_id=run_id,
            request_id=req_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            user_request=task.user_request,
            status=AgentStatus.EXECUTING,
        )
        exec_context = ExecutionContext(
            request_id=req_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            task_id=task.task_id,
        )

        await emit_agent_event(
            "AGENT_RESUMED",
            {"agent_run_id": run_id, "task_id": task_id, "remaining_steps": pending},
        )
        return await self.loop.run_task(task, state, exec_context)

    async def retry_task(self, task_id: str, request_id: str | None = None) -> AgentResult:
        """Retry a failed or interrupted task from the beginning."""
        task = await reset_task_for_retry(task_id)
        if task is None:
            return AgentResult(
                status=AgentStatus.FAILED,
                task_id=task_id,
                summary=f"No stored task found with id '{task_id}'.",
                error="TASK_NOT_FOUND",
            )

        run_id = f"run_{uuid.uuid4().hex[:8]}"
        req_id = request_id or f"req_{uuid.uuid4().hex[:8]}"
        state = AgentState(
            agent_run_id=run_id,
            request_id=req_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            user_request=task.user_request,
            status=AgentStatus.EXECUTING,
        )
        exec_context = ExecutionContext(
            request_id=req_id,
            session_id=task.session_id,
            conversation_id=task.conversation_id,
            task_id=task.task_id,
        )

        await emit_agent_event(
            "AGENT_RETRIED",
            {"agent_run_id": run_id, "task_id": task_id, "total_steps": len(task.steps)},
        )
        return await self.loop.run_task(task, state, exec_context)

    async def cancel_task(self, task_id: str, reason: str = "Task was cancelled by user.") -> bool:
        """Cancel a task and mark it terminal."""
        return await store_cancel_task(task_id, reason=reason)

    async def handle_user_request(
        self,
        user_input: str,
        session_id: str = "default-session",
        request_id: str | None = None,
        conversation_id: str | None = None,
        normalized_input: Any | None = None,
        resolved_request: Any | None = None,
        conversation_context: Any | None = None,
        working_context: Any | None = None,
    ) -> AgentResult:
        """Process user input end-to-end through the continuous agent lifecycle."""
        # 1. State Initialization & Deduplication
        if session_id in self._active_sessions:
            raise DuplicateRunError(f"Session '{session_id}' already has an active agent run.")

        self._active_sessions.add(session_id)
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        req_id = request_id or f"req_{uuid.uuid4().hex[:8]}"

        state = AgentState(
            agent_run_id=run_id,
            request_id=req_id,
            session_id=session_id,
            conversation_id=conversation_id,
            user_request=user_input,
            status=AgentStatus.RECEIVING_INPUT,
        )

        await emit_agent_event(
            "AGENT_STARTED",
            {
                "agent_run_id": run_id,
                "session_id": session_id,
                "request_id": req_id,
            },
        )

        try:
            return await asyncio.wait_for(
                self._execute_pipeline(
                    user_input,
                    state,
                    session_id,
                    conversation_id,
                    normalized_input=normalized_input,
                    resolved_request=resolved_request,
                    conversation_context=conversation_context,
                    working_context=working_context,
                ),
                timeout=self.config.AGENT_RUN_TIMEOUT_SECONDS,
            )
        finally:
            self._active_sessions.discard(session_id)

    async def _execute_pipeline(
        self,
        user_input: str,
        state: AgentState,
        session_id: str,
        conversation_id: str | None,
        normalized_input: Any | None = None,
        resolved_request: Any | None = None,
        conversation_context: Any | None = None,
        working_context: Any | None = None,
    ) -> AgentResult:
        """Internal pipeline execution within the timeout boundary."""
        # 1. Is this a request at all?
        #
        # The one gate in front of tool dispatch. A message that cannot plausibly be a request gets
        # a single line back and no task, so nothing downstream - the entity extractor, the keyword
        # cascade, the planner - is given anything to act on. It runs before normalisation because
        # the test is about the text itself, and because a turn that is going to be refused should
        # cost nothing.
        #
        # The status is WAITING_USER because that is what it is, and because both transports
        # (`ws.py` and `chat.py`) already deliver an AgentResult summary verbatim for a status that
        # is neither a completed chat turn nor a stopped action - so the line reaches the user
        # without a model call and without a second code path here.
        if not is_meaningful_request(user_input):
            state.status = AgentStatus.WAITING_USER
            logger.info("Input is not a request; nothing planned for %r.", user_input)
            await emit_agent_event(
                "AGENT_WAITING_USER",
                {"agent_run_id": state.agent_run_id, "reason": NOT_A_REQUEST_REPLY},
            )
            return AgentResult(
                status=AgentStatus.WAITING_USER,
                summary=NOT_A_REQUEST_REPLY,
                user_action_required=True,
            )

        # 2. NLP Normalization
        state.status = AgentStatus.UNDERSTANDING
        if normalized_input is None:
            normalized_input = self.nlp_service.normalize(
                raw_text=user_input,
                request_id=state.request_id,
                session_id=session_id,
                conversation_id=conversation_id,
            )

        # 3. Context & Entity Resolution
        if conversation_context is None:
            conv_ctx, references = self.context_manager.record_user_turn(
                session_id=session_id,
                normalized_input=normalized_input,
            )
        else:
            conv_ctx = conversation_context
            references = []

        if resolved_request is None:
            resolved_req = self.entity_service.resolve_request(
                normalized_input=normalized_input,
                context=conv_ctx,
                references=references,
            )
        else:
            resolved_req = resolved_request

        if working_context is None:
            working_ctx = self.working_context_manager.update(
                session_id=session_id,
                resolved_request=resolved_req,
                conversation_context=conv_ctx,
            )
        else:
            working_ctx = working_context

        # 4. Reasoning Engine
        state.status = AgentStatus.REASONING
        reasoning_input = ReasoningInput(
            normalized_input=normalized_input,
            working_context=working_ctx,
            resolved_request=resolved_req,
        )
        reasoning_decision = await self.reasoning_engine.reason(reasoning_input)

        # 5. Decision Routing
        state.status = AgentStatus.DECIDING
        route_decision = self.decision_router.route(reasoning_decision, reasoning_input)

        await emit_agent_event(
            "INTENT_DETECTED",
            {
                "agent_run_id": state.agent_run_id,
                "session_id": session_id,
                "request_id": state.request_id,
                "route_type": route_decision.route_type.value,
                "target_capability": route_decision.target_capability.value if route_decision.target_capability else None,
                "reason": route_decision.reason,
            },
        )

        # Handle Immediate Responses (No Task Execution Needed)
        #
        # A degraded decision is the reasoning engine saying it could not classify this request at
        # all, so a DIRECT_RESPONSE route on one is a default rather than a finding. Answering it
        # here put the engine's own goal on the screen - for an unrecognised action request that
        # goal is an echo of the user's words - under COMPLETED, which is how "shutdown karo"
        # reported itself as done without anything being shut down. Those requests go on to the
        # keyword routes below, which need no model, and are only answered if something there can
        # act on them.
        if (
            route_decision.route_type in (RouteType.DIRECT_RESPONSE, RouteType.MEMORY_RESPONSE)
            and not reasoning_decision.is_degraded
        ):
            state.status = AgentStatus.COMPLETED
            summary = route_decision.goal or "Direct response generated."
            self.working_context_manager.record_assistant_response(session_id, summary)
            await emit_agent_event("AGENT_COMPLETED", {"agent_run_id": state.agent_run_id, "summary": summary})
            return AgentResult(
                status=AgentStatus.COMPLETED,
                summary=summary,
            )

        if route_decision.route_type == RouteType.SAFE_REFUSAL:
            state.status = AgentStatus.ABORTED
            await emit_agent_event(
                "AGENT_ABORTED", {"agent_run_id": state.agent_run_id, "reason": "Refused unsafe action"}
            )
            return AgentResult(
                status=AgentStatus.ABORTED,
                summary=route_decision.goal or "Action refused for safety.",
                error="SAFE_REFUSAL",
            )

        if route_decision.route_type == RouteType.CLARIFICATION:
            state.status = AgentStatus.WAITING_USER
            await emit_agent_event(
                "AGENT_WAITING_USER", {"agent_run_id": state.agent_run_id, "reason": route_decision.reason}
            )
            return AgentResult(
                status=AgentStatus.WAITING_USER,
                user_action_required=True,
                summary=route_decision.reason,
            )

        # 6. Task Planning & Step Assembly
        state.status = AgentStatus.PLANNING
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        state.task_id = task_id

        # Multi-Step Browser Goal Planning (Phase 2.18)
        # A degraded decision is excluded deliberately: this shortcut is entered on one word
        # ("youtube") in a request nothing could classify, and letting that drive real browser
        # navigation is a guess with side effects. The keyword cascade below is what an unhandled
        # request gets instead.
        if not reasoning_decision.is_degraded and self.tool_registry.get("browser.open") and (
            route_decision.route_type == RouteType.BROWSER_ACTION
            or route_decision.target_capability == TargetCapability.BROWSER
            or "youtube" in user_input.lower()
        ):
            plan = self.browser_planner.create_plan(goal=user_input, session_id=session_id)
            exec_context = ExecutionContext(
                request_id=state.request_id,
                session_id=state.session_id,
                conversation_id=state.conversation_id,
                task_id=task_id,
            )
            executed_plan = await self.browser_planner.execute_plan(plan, exec_context)
            if executed_plan.status == PlanStatus.COMPLETED:
                state.status = AgentStatus.COMPLETED
                self.working_context_manager.record_assistant_response(session_id, executed_plan.summary)
                await emit_agent_event("AGENT_COMPLETED", {"agent_run_id": state.agent_run_id, "summary": executed_plan.summary})
                return AgentResult(
                    status=AgentStatus.COMPLETED,
                    task_id=task_id,
                    summary=executed_plan.summary,
                    metadata={"plan_id": executed_plan.plan_id, "steps_count": len(executed_plan.steps)},
                )
            else:
                state.status = AgentStatus.FAILED
                err_msg = executed_plan.error or "Browser plan execution failed."
                await emit_agent_event("AGENT_FAILED", {"agent_run_id": state.agent_run_id, "error": err_msg})
                return AgentResult(
                    status=AgentStatus.FAILED,
                    task_id=task_id,
                    summary=f"Failed to complete browser goal: {err_msg}",
                    error=err_msg,
                )

        # Standard Tool Execution Flow - one request may decompose into several steps.
        def _resolve_part(part_text: str) -> Any:
            """Re-extract entities for one part of a chained request, against the same
            conversation context but only that part's own text."""
            part_normalized = self.nlp_service.normalize(raw_text=part_text, session_id=session_id)
            return self.entity_service.resolve_request(
                normalized_input=part_normalized,
                context=conv_ctx,
                references=references,
            )

        planned_steps = await self.task_planner.create_plan(
            user_input, route_decision, resolved_req, sub_resolver=_resolve_part
        )
        if not planned_steps:
            # No registered capability matched this request. Say so honestly instead of
            # falling back to an unrelated tool and reporting a fabricated success.
            #
            # For a degraded decision this is the end of the road: the reasoning engine could not
            # classify the request and no keyword route can act on it either, so the honest report
            # is a failure that says the request was not carried out. COMPLETED is wrong here even
            # with an honest sentence - it is the status the UI reads as "done" - and a failure is
            # what the transport already renders as the action not having happened.
            if reasoning_decision.is_degraded:
                summary = (
                    "I could not do that - I could not work out which action you wanted, and nothing "
                    "was changed. Try naming the app, file or setting you mean."
                )
                state.status = AgentStatus.FAILED
                self.working_context_manager.record_assistant_response(session_id, summary)
                await emit_agent_event(
                    "AGENT_FAILED",
                    {"agent_run_id": state.agent_run_id, "task_id": task_id, "error": summary},
                )
                return AgentResult(
                    status=AgentStatus.FAILED,
                    task_id=task_id,
                    summary=summary,
                    error="UNRECOGNISED_REQUEST",
                )

            summary = "I'm not sure what specific action to take here - could you be more specific (which app, file, or folder)?"
            state.status = AgentStatus.COMPLETED
            self.working_context_manager.record_assistant_response(session_id, summary)
            await emit_agent_event("AGENT_COMPLETED", {"agent_run_id": state.agent_run_id, "summary": summary})
            return AgentResult(status=AgentStatus.COMPLETED, task_id=task_id, summary=summary)

        task = self._build_task(
            planned_steps,
            user_input=user_input,
            session_id=session_id,
            conversation_id=conversation_id,
            task_id=task_id,
        )

        exec_context = ExecutionContext(
            request_id=state.request_id,
            session_id=state.session_id,
            conversation_id=state.conversation_id,
            task_id=task_id,
        )

        # 7. Run Agent Execution Loop
        result = await self.loop.run_task(task, state, exec_context)

        # Update working context if completed
        if result.status == AgentStatus.COMPLETED:
            summary = result.summary
            # A plan can hold several steps now, so find the web search rather than
            # assuming the task's only step was one.
            search_step = next(
                (
                    s
                    for s in task.steps
                    if s.tool_call and s.tool_call.tool_name == "web.search" and s.tool_result and s.tool_result.data
                ),
                None,
            )
            if search_step:
                data = search_step.tool_result.data
                results = data.get("results", [])
                if results:
                    top_items = [f"- [{r.get('title', '')}]({r.get('url', '')}): {r.get('snippet', '')}" for r in results[:3]]
                    summary = f"Found {len(results)} web search results for '{data.get('query')}':\n" + "\n".join(top_items)
            self.working_context_manager.record_assistant_response(session_id, summary)
            result.summary = summary

        return result

    def _resolve_tool_and_args(self, route, resolved_req, text: str) -> tuple[str | None, dict[str, Any]]:
        """Map RouteDecision and extracted entities into registered tool call specification."""
        # -1. Clear Chat / Conversation History
        if is_clear_chat_command(text):
            return "system.clear_chat", {}

        # 0. Web Search (Phase 2.15)
        if (

            route.target_capability == TargetCapability.WEB_SEARCH
            or route.route_type == RouteType.WEB_SEARCH
            or (hasattr(route, "source_decision") and route.source_decision == DecisionType.WEB_SEARCH)
            or "google par" in text.lower()
            or "web par" in text.lower()
            or "online search" in text.lower()
            or "latest news" in text.lower()
            or "ai news" in text.lower()
            or "official docs" in text.lower()
        ):
            clean_query = text
            # Strip common command words and query wrappers
            clean_query = re.sub(
                r"\b(?:google\s+(?:par|pe)?|web\s+(?:par|pe)?|online|internet\s+(?:par|pe)?|search\s+karo|search\s+kar\s+do|search|dhundho|khojo|batao|kholo|ke\s+baare\s+mein|bataiye|please|karo|do)\b",
                "",
                clean_query,
                flags=re.IGNORECASE,
            ).strip().strip("'\"`")
            if not clean_query:
                clean_query = text.strip()
            return "web.search", {"query": clean_query, "max_results": 5}

        # 1. System Open Application
        # Naming an app is not asking to launch it. The router tags anything mentioning a
        # known application as APPLICATION_CONTROL, so trusting that tag alone made
        # "chrome process dhundo" and "chrome kitna ram use kar raha hai" both *launch*
        # Chrome. The verb decides; the capability alone is only a last resort, applied at
        # the end of this cascade once no more specific intent has matched.
        #
        # `application_command` is what decides, and it decides on the sentence's shape rather
        # than on whether a word from an app's name appears anywhere in it - see its docstring
        # for the two ways that used to be enough.
        launch_target = _application_command(text, resolved_req, _LAUNCH_COMMAND)
        if launch_target:
            return "system.open_application", {"application": launch_target}

        # 2. System Search Files & Folders
        if (
            "dhundho" in text.lower()
            or "search" in text.lower()
            or "find" in text.lower()
            or "khojo" in text.lower()
            or "kahan hai" in text.lower()
        ):
            search_query = "report.pdf"
            search_scope = "Downloads"
            if resolved_req and resolved_req.entities:
                for ent in resolved_req.entities:
                    if ent.normalized_value:
                        search_query = str(ent.normalized_value)
                        break
            return "system.search_files", {"query": search_query, "scope": search_scope}

        # 3. Controlled File Operations (Phase 2.12)
        if (
            "rename" in text.lower()
            or "copy" in text.lower()
            or "move" in text.lower()
            or "delete" in text.lower()
            or "naam badlo" in text.lower()
            or "hatao" in text.lower()
            or "mitao" in text.lower()
            or "shift karo" in text.lower()
        ):
            text_lower = text.lower()
            op = "rename"
            if "delete" in text_lower or "hatao" in text_lower or "mitao" in text_lower:
                op = "delete"
            elif "copy" in text_lower or "duplicate" in text_lower:
                op = "copy"
            elif "move" in text_lower or "shift" in text_lower:
                op = "move"
            elif "rename" in text_lower or "naam" in text_lower or "badlo" in text_lower:
                op = "rename"

            # Initialize defaults
            source = None
            destination = None

            active_obj = None
            if resolved_req and hasattr(resolved_req, "active_object"):
                active_obj = getattr(resolved_req, "active_object", None)
            if not active_obj and resolved_req and hasattr(resolved_req, "entities"):
                for ent in resolved_req.entities:
                    if ent.normalized_value:
                        active_obj = str(ent.normalized_value)
                        break

            # 1. Hindi "X ko Y (mein) [move/copy/rename] karo"
            if " ko " in text:
                parts = text.split(" ko ", 1)
                src_cand = parts[0].strip().strip("'\"`")
                # Remove leading verbs/words
                src_cand = re.sub(r"^(?:ye|yeh|this|the|file|folder)\s+", "", src_cand, flags=re.IGNORECASE)
                source = src_cand.strip()

                rest = parts[1].strip()
                # Remove trailing action words
                rest_clean = re.sub(r"\b(?:mein|me|copy|move|rename|shift|badlo|karo|kar\s+do|kar|do|drive)\b", "", rest, flags=re.IGNORECASE).strip().strip("'\"`")
                if rest_clean:
                    destination = rest_clean
            # 2. English "rename/copy/move [file/folder] X to Y"
            elif re.search(r"\b(?:rename|copy|move)\s+(?:file\s+|folder\s+)?(.+?)\s+(?:to|into|in)\s+(.+)", text, re.IGNORECASE):
                m = re.search(r"\b(?:rename|copy|move)\s+(?:file\s+|folder\s+)?(.+?)\s+(?:to|into|in)\s+(.+)", text, re.IGNORECASE)
                if m:
                    source = m.group(1).strip().strip("'\"`")
                    destination = m.group(2).strip().strip("'\"`")

            # 3. Quoted substrings
            elif len(re.findall(r"['\"]([^'\"]+)['\"]", text)) >= 2:
                q = re.findall(r"['\"]([^'\"]+)['\"]", text)
                source = q[0].strip()
                destination = q[1].strip()
            elif len(re.findall(r"['\"]([^'\"]+)['\"]", text)) == 1:
                source = re.findall(r"['\"]([^'\"]+)['\"]", text)[0].strip()
            else:
                words = re.findall(r"\b([a-zA-Z0-9_\-\.]+\.[a-zA-Z0-9]+)\b", text)
                if len(words) >= 2:
                    source = words[0]
                    destination = words[1]
                elif len(words) == 1:
                    source = words[0]

            # Context reference resolution (e.g. "isko rename karo", "ye delete karo")
            if (not source or source.lower() in {"ye", "yeh", "this", "it", "isko", "file", "folder"}) and active_obj:
                source = str(active_obj)

            if not source:
                source = "report.txt"

            return "system.file_operations", {
                "operation": op,
                "source": source,
                "destination": destination,
            }


        # 4. System Create Folder
        #
        # A creation verb, not the bare word "folder". On its own, "folder" matched any sentence
        # that merely mentioned one, so "compress the folder" and "empty the recycle bin" created
        # a directory named MJ and reported the request handled - the same failure this rule was
        # meant to avoid, reached by a different route. Naming a folder is not asking to create one.
        if "bana" in text.lower() or "create" in text.lower() or re.search(
            r"\b(?:folder|directory|dir)\s+(?:banao|bana|create|make|banani|bana\s+do)\b", text.lower()
        ):
            folder_name = "MJ"
            if resolved_req and resolved_req.entities:
                for ent in resolved_req.entities:
                    if ent.normalized_value:
                        folder_name = str(ent.normalized_value)
                        break
            return "system.create_folder", {"name": folder_name, "path": "Downloads"}


        # 4. System Volume Control
        if (
            "volume" in text.lower()
            or "mute" in text.lower()
            or "unmute" in text.lower()
            or "awaaz" in text.lower()
            or "sound" in text.lower()
        ):
            action = "get"
            value = None
            text_lower = text.lower()
            if "unmute" in text_lower:
                action = "unmute"
            elif "mute" in text_lower:
                action = "mute"
            elif "badha" in text_lower or "increase" in text_lower or "up" in text_lower:
                action = "increase"
                value = 10.0
            elif "kam" in text_lower or "decrease" in text_lower or "down" in text_lower or "ghata" in text_lower:
                action = "decrease"
                value = 10.0
            elif "set" in text_lower or "kar do" in text_lower or "percent" in text_lower or "%" in text_lower:
                action = "set"
                value = 50.0

            # Extract numeric value if present
            num_match = re.search(r"\b(\d{1,3})\b", text)
            if num_match:
                extracted_num = float(num_match.group(1))
                if action == "get":
                    action = "set"
                value = extracted_num

            return "system.volume_control", {"action": action, "value": value}

        # 5. System Brightness Control
        if "brightness" in text.lower() or "roshni" in text.lower():
            action = "get"
            value = None
            text_lower = text.lower()
            if "badha" in text_lower or "increase" in text_lower or "up" in text_lower:
                action = "increase"
                value = 10.0
            elif "kam" in text_lower or "decrease" in text_lower or "down" in text_lower or "ghata" in text_lower:
                action = "decrease"
                value = 10.0
            elif "set" in text_lower or "kar do" in text_lower or "percent" in text_lower or "%" in text_lower:
                action = "set"
                value = 50.0

            # Extract numeric value if present
            num_match = re.search(r"\b(\d{1,3})\b", text)
            if num_match:
                extracted_num = float(num_match.group(1))
                if action == "get":
                    action = "set"
                value = extracted_num

            return "system.brightness_control", {"action": action, "value": value}

        # 6. System Process Monitor (Phase 2.9)
        # A resource question about a named app ("chrome kitna ram use kar raha hai") is a
        # process lookup, not a system-wide overview and certainly not a launch.
        app_resource_question = route.target_capability == TargetCapability.APPLICATION_CONTROL and any(
            word in text.lower() for word in ("ram", "memory", "cpu", "usage", "use kar raha")
        )
        if (
            "process" in text.lower()
            or "processes" in text.lower()
            or "running" in text.lower()
            or "heavy chal" in text.lower()
            or "kaun use kar raha" in text.lower()
            or "kaun kha raha" in text.lower()
            or app_resource_question
        ):
            text_lower = text.lower()
            if app_resource_question:
                named_app = _first_entity(resolved_req, default="")
                if named_app:
                    return "system.process_monitor", {"action": "find", "query": named_app.lower()}
            if "cpu" in text_lower or "heavy" in text_lower:
                return "system.process_monitor", {"action": "top_cpu", "limit": 10}
            if "ram" in text_lower or "memory" in text_lower:
                return "system.process_monitor", {"action": "top_memory", "limit": 10}
            if "kitne" in text_lower or "count" in text_lower or "total" in text_lower:
                return "system.process_monitor", {"action": "count"}
            if "chrome" in text_lower:
                return "system.process_monitor", {"action": "find", "query": "chrome"}
            return "system.process_monitor", {"action": "list", "limit": 20}

        # 7. System Resource Overview / Task Manager (Phase 2.10)
        if (
            "task manager" in text.lower()
            or "overview" in text.lower()
            or "status" in text.lower()
            or "kya chal raha" in text.lower()
            or "load" in text.lower()
            or "healthy" in text.lower()
            or "cpu kitna" in text.lower()
            or "ram kitni" in text.lower()
            or "memory kitni" in text.lower()
        ):
            text_lower = text.lower()
            if "cpu" in text_lower and "ram" not in text_lower:
                return "system.system_overview", {"action": "cpu"}
            if ("ram" in text_lower or "memory" in text_lower) and "cpu" not in text_lower:
                return "system.system_overview", {"action": "memory"}
            if "health" in text_lower or "load" in text_lower:
                return "system.system_overview", {"action": "health"}
            return "system.system_overview", {"action": "overview"}

        # 8. Windows Window Control (Phase 2.11)
        if (
            "window" in text.lower()
            or "windows" in text.lower()
            or "minimize" in text.lower()
            or "maximize" in text.lower()
            or "restore" in text.lower()
            or "focus" in text.lower()
            or "snap" in text.lower()
            or "samne lao" in text.lower()
            or "chhota karo" in text.lower()
            or "bada karo" in text.lower()
            or "foreground" in text.lower()
        ):
            text_lower = text.lower()
            action = "focus"
            target = None

            if "list" in text_lower or "all" in text_lower or "dikhao" in text_lower:
                return "system.window_control", {"action": "list"}
            if "active" in text_lower or "current" in text_lower or "foreground" in text_lower:
                return "system.window_control", {"action": "active"}
            if "minimize" in text_lower or "chhota" in text_lower or "hide" in text_lower:
                action = "minimize"
            elif "maximize" in text_lower or "bada" in text_lower or "full" in text_lower:
                action = "maximize"
            elif "restore" in text_lower or "normal" in text_lower:
                action = "restore"
            elif "close" in text_lower or "band" in text_lower:
                action = "close"
            elif "snap" in text_lower:
                action = "snap"
            elif "find" in text_lower or "search" in text_lower:
                action = "find"

            # Detect target application name if present
            for app in ["notepad", "chrome", "code", "vscode", "explorer", "calculator", "word", "excel"]:
                if app in text_lower:
                    target = app
                    break

            return "system.window_control", {"action": action, "target": target}

        # 9. System Info
        #
        # Keyed on the two words together, not on either alone. On its own, "system" matched any
        # sentence with the word in it, so "shut down the system" and "lock the system" read as a
        # request for system information - which reports the question being answered when the thing
        # asked for was a power action. A request to be told about the machine has to say so.
        lower_text = text.lower()
        if "system info" in lower_text or "system ki info" in lower_text or re.search(
            r"\b(?:system|pc|computer)\s+(?:info|information|details?|status)\b", lower_text
        ):
            return "system.get_system_info", {}

        # 10. File Explorer / My Computer / known folders / drives (Phase 2.4).
        # Anything the reasoning layer already classified as FILESYSTEM that didn't match
        # search/rename-copy-move/create-folder above is almost always "open a place" -
        # This PC, a drive, Downloads/Desktop/Documents/etc. Let the location resolver's
        # own alias matching interpret the raw text; if it truly cannot, the tool raises a
        # structured error instead of a wrong-but-successful-looking action.
        if route.target_capability == TargetCapability.FILESYSTEM:
            return "system.open_system_location", {"target": text}

        # 11. Application capability with no more specific intent - "chrome", "notepad".
        # Last in the cascade on purpose: naming an app only means "launch it" once every
        # rule that could interpret the sentence differently has declined it.
        if route.target_capability == TargetCapability.APPLICATION_CONTROL:
            named_app, app_spellings = _named_application(resolved_req)
            # "close notepad" and "notepad band karo" name an app too. Without this they fell through to
            # the launcher and opened the very thing they asked to close.
            if named_app and _application_command(text, resolved_req, _CLOSE_COMMAND):
                return "system.window_control", {"action": "close", "target": named_app}
            # A bare app name is still a request to open it - but only that. `APPLICATION_CONTROL` is
            # the capability every sentence falls through to when no more specific one matched, so
            # reading it as "open the app it mentions" made every sentence that happened to contain
            # the word "word", "excel" or "terminal" try to launch that program. See
            # `_application_command`: this now requires the message to *be* the app, and
            # `named_app or "Notepad"` is gone with it, because defaulting to Notepad meant any
            # sentence with a launch verb in it opened Notepad whether or not Notepad was mentioned.
            if named_app and _is_bare_application_name(text, app_spellings):
                return "system.open_application", {"application": named_app}

        # No keyword or capability matched anything the registry can do. Returning a
        # made-up "system.open_application: Notepad" here used to silently perform an
        # unrelated action and report success - never fabricate an action; let the caller
        # fall back to a plain conversational response instead.
        return None, {}



_default_agent_controller: AgentController | None = None


def get_default_agent_controller() -> AgentController:
    """Return singleton AgentController instance."""
    global _default_agent_controller
    if _default_agent_controller is None:
        _default_agent_controller = AgentController()
    return _default_agent_controller

