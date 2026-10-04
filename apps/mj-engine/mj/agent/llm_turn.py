"""One chat turn handled by a model that can call the PC's tools.

Until now text chat had no model in the loop for actions: a keyword cascade guessed the tool, and of 41
everyday commands it routed 17 correctly, sent 7 to the wrong tool or with the wrong arguments (including
"close notepad", which opened it), and let 17 fall through to a chat reply that claimed nothing was
connected. Even a correct route ended in "All 1 task step(s) completed", so a question like "cpu kitna use
ho raha hai" never showed its answer. Voice already let Gemini choose tools; this gives text chat the same.

A turn is one streaming request to the model with the tool catalogue attached (`llm_tools`):

* If the model just answers, its words are the reply and they stream to the user as they arrive, so a
  conversational message costs no more than it did before.
* If it asks for tools, they run through the same AgentLoop as everything else, so the permission
  engine, confirmations, verification and recovery apply exactly as they do to a keyword-routed action.
  The model chooses *what* to attempt; it never decides whether it is allowed.
* MJ then reports the real outcome. The model is given what actually happened and words it in the
  user's language; if it cannot be reached for that, a plain factual line is used instead, so an action
  that ran is never left unreported.

`LLMTurnRunner.open` returns None when this cannot be used (disabled, no provider, a model without
function calling, or no answer in time). The caller then takes the keyword path, which needs no model.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from mj.agent.errors import DuplicateRunError
from mj.agent.events import emit_agent_event
from mj.agent.llm_tools import (
    LLM_TOOL_NAMES,
    build_llm_tool_specs,
    prepare_llm_call,
    resolve_llm_tool_name,
)
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.outcome_text import outcome_text
from mj.agent.planner import MAX_PLAN_STEPS, PlannedStep
from mj.ai.base import (
    AIProvider,
    AIRequest,
    AIStreamEvent,
    AIToolCall,
    ChatMessagePayload,
    TextDelta,
    ToolCallsReady,
)
from mj.ai.prompt import build_chat_messages
from mj.core.config import Settings
from mj.core.errors import AIException, AIRequestException
from mj.documents.prompt import attach_passages
from mj.domain.task import Task
from mj.execution.models import ExecutionContext
from mj.nlp.request_guard import is_meaningful_request
from mj.preferences.models import UserPreferences
from mj.tools.registry import ToolRegistry

logger = logging.getLogger("mj.agent.llm_turn")

MAX_HISTORY_MESSAGES = 8
"""Recent messages sent with a tool-enabled request. The catalogue already takes ~2k tokens, and a local
model may only have 4k of context, so the full history window is not affordable here."""

MAX_RESULT_CHARS = 1500
"""How much of one tool's output is shown to the model. Process lists and file searches can be huge."""

TOOL_USE_GUIDANCE = """

TOOLS
You can act on the user's Windows PC by calling the functions provided. Rules:
- When the user asks you to do something on the PC or wants live information about it (open an app or \
folder, volume, brightness, files, windows, processes, CPU or RAM, web search), call the matching function. \
Never answer such a request from memory, and never say it is done without calling the function.
- Anything that can change or may be newer than your training - the latest or newest model, version or \
release, news, prices, scores, weather, "who is the current ..." - and any fact you are not sure of: call \
web__search first, then answer in one or two sentences from what it found and say which site it came from. \
Never answer these from memory.
- Use the user's own words for names and values (app, file, folder, numbers). Do not invent paths or values. \
Ask one short question only for a detail the user must supply and you cannot guess; act on the rest, never \
ask whether to go ahead, and never ask again for one you already asked for.
- Call one function per action. Call several in one turn only when the user asked for several separate things.
- Greetings, opinions, explanations and settled general knowledge (things that do not change) need no \
function: just answer.
- If no provided function can do what was asked (for example sending email, installing software or \
changing Windows settings), say plainly that MJ cannot do that yet. Do not use a different function to \
approximate it.
- Wi-Fi and Bluetooth are switched with system__radio_control. Locking, sleeping, restarting and shutting down \
the PC use system__power_control ("pc band karo" = shut down).
- Websites (YouTube, Gmail, Google and so on) are opened with browser__navigate and a full https URL, never \
with system__open_application, which is for desktop programs.
- On a webpage that is already open, browser__click and browser__scroll act on it. Everything else still \
goes through the tool that opens or finds it.
- Deleting files always goes through system__delete_file, which asks the user to confirm first.
- Hinglish verbs: kholo, chalu karo, chalao = open or start; band karo, bandh kar do = CLOSE or turn off (the \
opposite of open); badhao = increase; kam karo, ghatao = decrease; dhundo, khojo = search; banao = create.
- Every new action or live-information request needs its own function call in the current turn. An earlier \
reply that says something was done does not mean it is still true, and is never a reason to skip the call.
- Only calling a function makes an action happen. Saying it in words does not."""

TURN_REMINDER = (
    "\n\n[MJ note: if this asks for an action on the PC, for live information about it, or for anything recent "
    "or changing (latest, news, price, score, weather), call the function now. Do not say anything was done, or "
    "give a value, unless a function you called in this turn produced it. "
    "Do not ask 'are you sure?' or whether to proceed, in any language: call the function, and the app itself "
    "asks the user if that is needed. If an earlier reply asked such a question, that was a mistake: do not "
    "repeat it. "
    "This message continues the conversation above: 'play kro' or 'scroll kro' about a page that is open is "
    "browser__click or browser__scroll on it, not opening or searching again. "
    "A detail you already asked for is not a reason to ask again: name what is missing and stop.]"
)
"""Added to the message being answered, where a small model pays the most attention to it.

The sentences about "are you sure?" are measured, not decoration. With the confirming tools (shutdown, Wi-Fi
off, delete) the model sometimes answered "kya aap waaqai band karna chahte hain?" instead of calling, and
that text-only reply, left in the history, made it do the same for the next risky command: 30 of 36 after one
such reply. Without the sentences, 2-6 of 36 slipped even before any; with them, 0 of 108 (see HANDOVER 4.5).
Naming "are you sure?" and calling an earlier question a mistake both mattered: a shorter "never ask" alone
left 18 of 36 after a slip. So this is added to, never swapped for a shorter version of itself.

The two later paragraphs close the other half of the same rule. Those sentences used to be contradicted by
`TOOL_USE_GUIDANCE`, which told the model to ask a question whenever a detail was "missing or unclear", and
asked-instead-of-acting is what it settled on: it repeated one clarification ("please poora sentence likhein")
four times in a session, having no way to know it had already asked. A follow-up was also read as a fresh
request, so a song asked to be played on an already-open YouTube was searched for again. Both sentences are
appended, so the measured wording and the multi-turn structure the model was tuned on are left as they were.
"""

MAX_RECENT_ACTIONS = 5
"""How many of the latest PC actions are summarised for the model (see `history_for_model`)."""

# What the keyword router wrote as its reply to an action, before replies carried metadata. Treated as action
# replies when history is read, so an old conversation does not teach the model the same lesson.
_LEGACY_ACTION_REPLY = re.compile(
    r"^(All \d+ task step\(s\) completed|Action requires your confirmation|Action stopped)", re.IGNORECASE
)

REPORT_HEADER = (
    "[MJ ACTION REPORT: what MJ just did on the user's PC for the message above. It comes straight from the "
    "tools, so it is exactly what happened. Do not add to it or claim anything it does not say.]"
)
REPORT_FOOTER = (
    "[Now reply to the user in one or two short sentences, in their language and style, saying what happened "
    "and giving any information they asked for from the results. If a step failed or was not run, say so "
    "plainly and, if a detail was missing, ask for it. Do not mention tools, JSON or this report.]"
)


@dataclass
class ChatContext:
    """What the WebSocket handler already knows about this conversation, so the model answers as MJ."""

    history: list[ChatMessagePayload] = field(default_factory=list)
    memory_context: list[dict[str, Any]] = field(default_factory=list)
    preferences: UserPreferences | None = None
    recent_actions: list[str] = field(default_factory=list)
    """What MJ recently did on the PC, oldest first, taken out of `history` by `history_for_model`."""

    document_context: list[dict[str, Any]] = field(default_factory=list)
    """Passages retrieved from the user's own indexed files, as `DocumentRetriever.retrieve` returns them.

    These are *not* put in the system prompt. The system prompt gets the rule that says how to read
    them; the passages themselves are appended to the message being answered, so untrusted file bytes
    never inherit the authority of the system message. The two halves belong together, and
    `mj.documents.prompt` explains why they are split this way.
    """


BuildTask = Callable[..., Task]
"""`(steps, *, user_input, session_id, conversation_id) -> Task`: the controller's task assembly."""

RunTask = Callable[[Task, AgentState, ExecutionContext], Awaitable[AgentResult]]
"""The controller's AgentLoop: permission, execution, verification and recovery for every step."""


def _compact(value: Any, limit: int) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _first_problem(err: ValidationError) -> str:
    errors = err.errors()
    first = errors[0] if errors else {}
    location = ".".join(str(part) for part in first.get("loc", ())) or "arguments"
    return f"{location}: {first.get('msg', 'invalid')}"


def history_for_model(rows: Iterable[Any]) -> tuple[list[ChatMessagePayload], list[str]]:
    """Stored messages as the model should see them, plus what MJ recently did on the PC.

    Replies to PC actions are taken out of the conversation, along with the commands that caused them. A
    reply like "Calculator khul gaya" reads the same whether a tool ran or not, and a model shown a few of
    them in a row learns that actions are done by saying so: measured on a local Qwen3, after two such replies
    it answered "band kar diya" in words, calling no tool, for 20 of the next 26 commands. What the actions
    were goes back in as a short note instead (see `context_note`), which is about the PC's state and has no
    reply in it to imitate.

    An assistant row counts as an action reply if its metadata lists `actions`, or (for conversations from
    before that was recorded) if it has the wording the keyword router gave such replies.
    """
    kept: list[ChatMessagePayload] = []
    actions: list[str] = []
    waiting: ChatMessagePayload | None = None  # a user message whose reply has not been seen yet

    for row in rows:
        content = str(row.content)
        if row.role == "user":
            if waiting is not None:
                kept.append(waiting)
            waiting = ChatMessagePayload(role="user", content=content)
        elif row.role == "assistant":
            metadata = getattr(row, "metadata_json", None) or {}
            done = list(metadata.get("actions") or [])
            if done or _LEGACY_ACTION_REPLY.match(content):
                actions.extend(done or ["an earlier command"])
                waiting = None  # the command that led to it goes too
            else:
                if waiting is not None:
                    kept.append(waiting)
                    waiting = None
                kept.append(ChatMessagePayload(role="assistant", content=content))
    if waiting is not None:
        kept.append(waiting)
    return kept, actions[-MAX_RECENT_ACTIONS:]


def context_note(actions: list[str]) -> str:
    """The note that tells the model what MJ recently did, appended to the message being answered."""
    if not actions:
        return ""
    return (
        "\n\n[MJ context, not from the user: the PC actions MJ has recently carried out, oldest first, for "
        'reference such as "close it" or "undo that". Do not repeat them unless asked: ' + "; ".join(actions) + ".]"
    )


def _label(tool_name: str, arguments: dict[str, Any]) -> str:
    """A short human line for the progress display, e.g. 'volume control (action=set, value=30)'."""
    base = tool_name.split(".")[-1].replace("_", " ")
    shown = ", ".join(f"{key}={value}" for key, value in arguments.items() if value not in (None, ""))
    return f"{base} ({shown[:80]})" if shown else base


class LLMTurn:
    """A turn in progress: `pieces()` yields the visible reply, running any requested tools on the way."""

    def __init__(
        self,
        *,
        runner: LLMTurnRunner,
        provider: AIProvider,
        settings: Settings,
        messages: list[ChatMessagePayload],
        user_input: str,
        session_id: str,
        request_id: str,
        conversation_id: str | None,
        first_event: AIStreamEvent,
        rest: AsyncIterator[AIStreamEvent],
        agent_run_id: str,
    ) -> None:
        self._runner = runner
        self._provider = provider
        self._settings = settings
        self._messages = messages
        self._user_input = user_input
        self._session_id = session_id
        self._request_id = request_id
        self._conversation_id = conversation_id
        self._first = first_event
        self._rest = rest
        self._agent_run_id = agent_run_id
        self._closed = False
        self.result: AgentResult | None = None
        """The outcome of the tools that ran, or None if the model just answered."""
        self.finish_reason: str | None = None
        """Why the last piece of the reply ended ('length' means it was cut off at the token budget)."""
        self.used_tools = False
        self.actions: list[str] = []
        """What this turn did on the PC, one line per action, with its outcome. Saved with the reply, so later
        turns can be told what was done without being shown a reply to imitate (see `history_for_model`)."""

    # ------------------------------------------------------------------ public

    async def pieces(self) -> AsyncIterator[str]:
        """Yield the reply as it is produced. Tools run, and are reported, after the model's own words."""
        spoke = False
        try:
            calls: list[AIToolCall] = []
            async for event in self._events():
                if isinstance(event, TextDelta):
                    if event.text.strip():
                        spoke = True
                    yield event.text
                elif isinstance(event, ToolCallsReady):
                    calls.extend(event.calls)
            self.finish_reason = getattr(self._provider, "last_stream_finish_reason", None)

            if not calls:
                await emit_agent_event(
                    "AGENT_COMPLETED", {"agent_run_id": self._agent_run_id, "summary": "Direct response generated."}
                )
                return

            self.used_tools = True
            steps, problems = self._runner.plan(calls)
            task: Task | None = None
            if steps:
                task, self.result = await self._runner.execute(
                    steps,
                    user_input=self._user_input,
                    agent_run_id=self._agent_run_id,
                    request_id=self._request_id,
                    session_id=self._session_id,
                    conversation_id=self._conversation_id,
                )
            else:
                await emit_agent_event(
                    "AGENT_COMPLETED",
                    {"agent_run_id": self._agent_run_id, "summary": "Nothing to run: " + "; ".join(problems)},
                )

            self.actions = self._runner.describe_actions(steps, self.result)

            if self.result is not None and self.result.status not in (AgentStatus.COMPLETED, AgentStatus.FAILED):
                # A confirmation prompt, a permission block or a cancel: the engine's own wording is the
                # right thing to show, and the model has nothing to add to it.
                yield ("\n\n" if spoke else "") + self._runner.describe_stopped(self.result)
                return

            report = self._runner.build_report(task, self.result, problems)
            wrote = False
            async for text in self._followup(report):
                if text.strip() and not wrote and spoke:
                    yield "\n\n"
                if text.strip():
                    wrote = True
                yield text
            if not wrote:
                yield ("\n\n" if spoke else "") + self._runner.fallback_text(task, self.result, problems)
        except asyncio.CancelledError:
            raise
        except Exception:
            await emit_agent_event(
                "AGENT_FAILED", {"agent_run_id": self._agent_run_id, "error": "The reply could not be completed."}
            )
            raise
        finally:
            await self.aclose()

    async def aclose(self) -> None:
        """Release the model stream and the session. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        self._runner.release_session(self._session_id)
        aclose = getattr(self._rest, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()

    # ---------------------------------------------------------------- internals

    async def _events(self) -> AsyncIterator[AIStreamEvent]:
        yield self._first
        async for event in self._rest:
            yield event

    async def _followup(self, report: str) -> AsyncIterator[str]:
        """The model's own words about what happened, or nothing at all if it cannot be reached."""
        async for text in self._runner.report_reply(self._provider, self._settings, self._messages, report):
            yield text
        reason = getattr(self._provider, "last_stream_finish_reason", None)
        if reason:
            self.finish_reason = reason


class LLMTurnRunner:
    """Opens LLM turns and owns what they share: the tool catalogue, the planner and the executor."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        provider_factory: Callable[[Settings], AIProvider],
        settings_factory: Callable[[], Settings],
        build_task: BuildTask,
        run_task: RunTask,
        active_sessions: set[str],
        run_timeout: float = 60.0,
    ) -> None:
        self._registry = tool_registry
        self._provider_factory = provider_factory
        self._settings_factory = settings_factory
        self._build_task = build_task
        self._run_task = run_task
        self._active_sessions = active_sessions
        self._run_timeout = run_timeout
        self._specs: list[dict[str, Any]] | None = None

    # ------------------------------------------------------------------ gating

    def is_enabled(self, settings: Settings | None = None) -> bool:
        """Whether turns go through a model at all.

        `AGENT_LLM_ROUTING` is "auto" (use it when an AI endpoint is configured), "on" or "off". Tests never
        reach a network on their own, so "auto" is off under APP_ENV=test.
        """
        settings = settings or self._settings_factory()
        mode = (settings.AGENT_LLM_ROUTING or "auto").strip().lower()
        if mode == "off":
            return False
        if mode == "on":
            return True
        return settings.APP_ENV != "test" and settings.is_ai_configured

    def tool_specs(self) -> list[dict[str, Any]]:
        if self._specs is None:
            self._specs = build_llm_tool_specs(self._registry, LLM_TOOL_NAMES)
        return self._specs

    # ----------------------------------------------------------------- opening

    def request(
        self,
        messages: list[ChatMessagePayload],
        *,
        settings: Settings,
        temperature: float,
        tools: list[dict[str, Any]] | None,
        tool_choice: str | None = "auto",
    ) -> AIRequest:
        return AIRequest(
            model=settings.AI_MODEL or "qwen3:14b",
            messages=messages,
            temperature=temperature,
            max_tokens=settings.AI_MAX_TOKENS,
            stream=True,
            tools=tools,
            tool_choice=tool_choice if tools else None,
        )

    def _messages_for(self, user_input: str, chat: ChatContext) -> list[ChatMessagePayload]:
        """MJ's system prompt with the tool guidance added, then the recent conversation ending in this message."""
        turns = [m for m in chat.history if m.role != "system"][-MAX_HISTORY_MESSAGES:]
        if not turns or turns[-1].role != "user":
            turns.append(ChatMessagePayload(role="user", content=user_input))
        messages = build_chat_messages(
            turns,
            fallback_user_text=user_input,
            memory_context=chat.memory_context,
            preferences=chat.preferences,
            document_context=chat.document_context,
        )
        system = messages[0].model_copy(update={"content": messages[0].content + TOOL_USE_GUIDANCE})
        # Passages ride on the message being answered, after the user's own words, so the model reads
        # them as an attachment to the question rather than as part of the system instruction. The
        # rule that governs them is already in `system` above.
        return attach_passages([system, *messages[1:]], chat.document_context)

    async def open(
        self,
        user_input: str,
        *,
        session_id: str,
        request_id: str,
        conversation_id: str | None,
        chat: ChatContext | None = None,
        settings: Settings | None = None,
    ) -> LLMTurn | None:
        """Start a turn, or return None if the model path cannot be used for it (see the module docstring).

        `settings` is the live instance the caller is serving (the app's, which the Settings screen edits);
        without it the process-wide one is used.
        """
        # Input that is not a request never reaches the catalogue. "df" is two characters of a
        # mistyped key, and a model handed a tool list will find something in it to call for almost
        # any input at all - the live session ended with "df" launching Notepad, after MJ had
        # already told the user twice that the same kind of input was meaningless. Declining here,
        # before the provider is even built, is also the cheaper answer: the model is never asked.
        # The caller falls through to the keyword path, which applies the same test and replies in
        # one line (`AgentController._execute_pipeline`).
        if not is_meaningful_request(user_input):
            logger.info("Input is not a request; no model turn opened for %r.", user_input)
            return None

        settings = settings or self._settings_factory()
        if not self.is_enabled(settings) or not self.tool_specs():
            return None
        if session_id in self._active_sessions:
            raise DuplicateRunError(f"Session '{session_id}' already has an active agent run.")

        try:
            provider = self._provider_factory(settings)
        except Exception:  # a broken provider setup must not take the keyword path down with it
            logger.warning("No AI provider could be built for this turn", exc_info=True)
            return None
        if not hasattr(provider, "stream_events"):
            return None

        messages = self._messages_for(user_input, chat or ChatContext())
        note = context_note((chat or ChatContext()).recent_actions) + TURN_REMINDER
        reminded = [*messages[:-1], messages[-1].model_copy(update={"content": messages[-1].content + note})]
        request = self.request(reminded, settings=settings, temperature=0.3, tools=self.tool_specs())

        events = provider.stream_events(request)
        try:
            async with asyncio.timeout(settings.AGENT_LLM_ROUTER_TIMEOUT):
                first = await anext(events)
        except StopAsyncIteration:
            logger.info("The model gave no answer; using keyword routing for this message.")
            await self._quietly_close(events)
            return None
        except TimeoutError:
            logger.warning(
                "The model did not answer within %.0fs; using keyword routing for this message.",
                settings.AGENT_LLM_ROUTER_TIMEOUT,
            )
            await self._quietly_close(events)
            return None
        except Exception as err:  # noqa: BLE001 - any failure here means "fall back", never "fail the message"
            logger.warning("Model routing unavailable (%s); using keyword routing for this message.", err)
            await self._quietly_close(events)
            return None

        run_id = f"run_{uuid.uuid4().hex[:8]}"
        self._active_sessions.add(session_id)
        await emit_agent_event(
            "AGENT_STARTED", {"agent_run_id": run_id, "session_id": session_id, "request_id": request_id}
        )
        return LLMTurn(
            runner=self,
            provider=provider,
            settings=settings,
            messages=messages,
            user_input=user_input,
            session_id=session_id,
            request_id=request_id,
            conversation_id=conversation_id,
            first_event=first,
            rest=events,
            agent_run_id=run_id,
        )

    @staticmethod
    async def _quietly_close(events: AsyncIterator[AIStreamEvent]) -> None:
        aclose = getattr(events, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()

    def release_session(self, session_id: str) -> None:
        self._active_sessions.discard(session_id)

    # ---------------------------------------------------------------- planning

    def plan(self, calls: list[AIToolCall]) -> tuple[list[PlannedStep], list[str]]:
        """Turn the model's calls into steps that may run, and a note for each call that may not.

        A call is refused if it names a tool the model is not offered, if its arguments could not be read,
        or if they do not fit the tool's schema. Nothing is guessed at: the note goes back into the report,
        so the user is told (or asked) rather than a different action being run.
        """
        steps: list[PlannedStep] = []
        problems: list[str] = []
        seen: set[tuple[str, str]] = set()

        for call in calls:
            tool_name = resolve_llm_tool_name(call.name)
            if tool_name is None:
                problems.append(f"'{call.name}' is not something MJ can do")
                continue
            if call.error:
                problems.append(f"{tool_name}: not run, {call.error}")
                continue
            tool_name, arguments = prepare_llm_call(tool_name, call.arguments)
            tool = self._registry.get(tool_name)
            if tool is None:
                problems.append(f"{tool_name}: not available in this build")
                continue
            try:
                tool.args_schema.model_validate(arguments)
            except ValidationError as err:
                problems.append(f"{tool_name}: not run, invalid arguments ({_first_problem(err)})")
                continue

            key = (tool_name, json.dumps(arguments, sort_keys=True, default=str))
            if key in seen:
                continue  # the model asked for exactly the same thing twice
            seen.add(key)
            if len(steps) >= MAX_PLAN_STEPS:
                problems.append(f"{tool_name}: not run, at most {MAX_PLAN_STEPS} actions are done per request")
                continue
            steps.append(PlannedStep(description=_label(tool_name, arguments), tool_name=tool_name, arguments=arguments))

        return steps, problems

    async def execute(
        self,
        steps: list[PlannedStep],
        *,
        user_input: str,
        agent_run_id: str,
        request_id: str,
        session_id: str,
        conversation_id: str | None,
    ) -> tuple[Task, AgentResult]:
        """Run the steps through the AgentLoop, bounded by the same time limit as every agent run."""
        task = self._build_task(
            steps, user_input=user_input, session_id=session_id, conversation_id=conversation_id
        )
        state = AgentState(
            agent_run_id=agent_run_id,
            request_id=request_id,
            session_id=session_id,
            conversation_id=conversation_id,
            task_id=task.task_id,
            user_request=user_input,
            status=AgentStatus.EXECUTING,
        )
        context = ExecutionContext(
            request_id=request_id, session_id=session_id, conversation_id=conversation_id, task_id=task.task_id
        )
        try:
            result = await asyncio.wait_for(self._run_task(task, state, context), timeout=self._run_timeout)
        except TimeoutError:
            summary = f"Timed out after {self._run_timeout:.0f} seconds."
            await emit_agent_event(
                "AGENT_FAILED", {"agent_run_id": agent_run_id, "task_id": task.task_id, "error": summary}
            )
            result = AgentResult(
                status=AgentStatus.FAILED, task_id=task.task_id, summary=summary, error="AGENT_TIMEOUT"
            )
        return task, result

    # --------------------------------------------------------------- wording

    async def report_reply(
        self, provider: AIProvider, settings: Settings, messages: list[ChatMessagePayload], report: str
    ) -> AsyncIterator[str]:
        """The model's words about an action report, streamed; nothing at all if it cannot be reached.

        `messages` is the conversation as the tool request saw it, ending with the user's message; the report is
        added to that message.
        """
        last = messages[-1]
        reported = ChatMessagePayload(
            role="user", content=f"{last.content}\n\n{REPORT_HEADER}\n{report}\n{REPORT_FOOTER}"
        )
        # Same system prompt and tool catalogue as the request that chose the tools, with calls switched off.
        # A local model keeps only the last prompt's evaluation in memory, so a follow-up that started
        # differently would make the *next* message pay for the whole ~3k-token prefix again (measured: the
        # decision took 3.2s instead of 1.2s). Any call the model still makes here is ignored, never run.
        reported_messages = [*messages[:-1], reported]
        with_tools = self.request(
            reported_messages, settings=settings, temperature=0.4, tools=self.tool_specs(), tool_choice="none"
        )
        # Should an endpoint refuse that request itself (say it dislikes tool_choice="none"), the words matter
        # more than the cache: ask again with no tools at all before giving up on the model's own wording.
        plain = self.request(reported_messages, settings=settings, temperature=0.4, tools=None)

        for request in (with_tools, plain):
            produced = False
            try:
                async for event in provider.stream_events(request):
                    if isinstance(event, TextDelta) and event.text:
                        produced = True
                        yield event.text
                return
            except AIRequestException as err:
                if produced or request is plain:
                    logger.warning("The model could not word the action report (%s); using what there is.", err)
                    return
                logger.warning("The model refused the report request (%s); asking again without tools.", err)
            except AIException as err:
                # Before any word: the caller writes the outcome itself. After some: what was said stands.
                logger.warning(
                    "The model could not word the action report (%s); %s.",
                    err,
                    "keeping what it said" if produced else "using a plain summary",
                )
                return

    async def word_outcome(
        self,
        task: Task,
        result: AgentResult | None,
        problems: list[str],
        *,
        settings: Settings,
        chat: ChatContext,
    ) -> str:
        """The message for an action that finished (or was declined) after the chat turn that asked for it.

        Worded by the model in the user's language when one can be reached, and a plain factual account when
        not. Actions started by voice have no message of the user's to answer, so they always get the plain one.
        """
        text = ""
        if not task.user_request.startswith("[voice]") and self.is_enabled(settings):
            try:
                provider = self._provider_factory(settings)
                if hasattr(provider, "stream_events"):
                    messages = self._messages_for(task.user_request, chat)
                    report = self.build_report(task, result, problems)
                    async for piece in self.report_reply(provider, settings, messages, report):
                        text += piece
            except Exception:  # the plain account below stands in for anything that goes wrong here
                logger.warning("Could not have the model word the outcome of task %s", task.task_id, exc_info=True)
        return text.strip() or self.fallback_text(task, result, problems)

    # --------------------------------------------------------------- reporting

    @staticmethod
    def describe_actions(steps: list[PlannedStep], result: AgentResult | None) -> list[str]:
        """One line per planned step, saying whether it was done, for the conversation's record."""
        if result is None or result.status == AgentStatus.COMPLETED:
            suffix = ""
        elif result.status == AgentStatus.WAITING_CONFIRMATION:
            suffix = " (not done: waiting for the user to confirm)"
        elif result.status == AgentStatus.FAILED:
            suffix = " (failed)"
        else:
            suffix = " (not done)"
        return [f"{step.description}{suffix}" for step in steps]

    @staticmethod
    def describe_stopped(result: AgentResult) -> str:
        """The wording for a run that is waiting on the user or was stopped, as the keyword path words it."""
        if result.status == AgentStatus.WAITING_CONFIRMATION:
            return f"Action requires your confirmation: {result.summary}"
        if result.status in (AgentStatus.ABORTED, AgentStatus.FAILED):
            return f"Action stopped: {result.summary}"
        return result.summary or "I processed your request."

    @staticmethod
    def build_report(task: Task | None, result: AgentResult | None, problems: list[str]) -> str:
        """What actually happened, one line per step, for the model to put into words."""
        lines: list[str] = []
        for step in task.steps if task else []:
            call = step.tool_call
            if call is None:
                continue
            head = f"{call.tool_name} {_compact(call.arguments, 200)}"
            outcome = step.tool_result
            if outcome is None:
                lines.append(f"{head} -> NOT RUN")
            elif outcome.success:
                lines.append(f"{head} -> SUCCESS: {outcome_text(call.tool_name, outcome.data, MAX_RESULT_CHARS)}")
            else:
                message = outcome.error.message if outcome.error else "it failed"
                lines.append(f"{head} -> FAILED: {message}")
        lines += problems
        if result is not None and result.status == AgentStatus.FAILED:
            lines.append(f"The task was stopped: {result.summary}")
        return "\n".join(f"{index}. {line}" for index, line in enumerate(lines, start=1)) or "Nothing was run."

    @staticmethod
    def fallback_text(task: Task | None, result: AgentResult | None, problems: list[str]) -> str:
        """A plain factual account, for when the model cannot be reached to word one."""
        parts: list[str] = []
        for step in task.steps if task else []:
            call, outcome = step.tool_call, step.tool_result
            if call is None or outcome is None:
                continue
            label = _label(call.tool_name, call.arguments)
            if outcome.success:
                detail = outcome.data.get("message") if isinstance(outcome.data, dict) else None
                parts.append(str(detail) if detail else f"Done: {label}.")
            else:
                message = outcome.error.message if outcome.error else "it failed"
                parts.append(f"{label} failed: {message}")
        parts += [f"{problem[:1].upper()}{problem[1:]}." for problem in problems]
        if not parts and result is not None:
            return result.summary
        return " ".join(parts) or "I could not work out what to do with that."
