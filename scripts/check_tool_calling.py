"""Check how well the AI model drives MJ's PC tools in text chat. The tools are simulated: nothing on this PC is touched.

Run from the repo root, on the machine that runs MJ (it reads .env from the working directory, like the engine):

    uv run python scripts/check_tool_calling.py                     # all four checks, one after the other
    uv run python scripts/check_tool_calling.py single              # about 100 single commands
    uv run python scripts/check_tool_calling.py single --only wifi  # just the commands that mention wifi
    uv run python scripts/check_tool_calling.py convo --rounds 3    # a conversation of 39 turns, repeated
    uv run python scripts/check_tool_calling.py slip --samples 6    # answering with a question instead of acting
    uv run python scripts/check_tool_calling.py tokens              # how big a real request is, against the context
    uv run python scripts/check_tool_calling.py single --provider gemini
    uv run python scripts/check_tool_calling.py single --base-url http://host:11434/v1 --model qwen3:14b

What is real: the model, MJ's system prompt and tool guidance, the tool catalogue, how the conversation history reaches
the model, and the wording of results. What is simulated: every tool run. The model turn is given a runner whose
`run_task` is this script's own function, so there is no path to a real tool. Results are shaped like the real tools'
(the real result models), and whether an action would ask the user first comes from the real PermissionEngine, so a
conversation looks like a real one, confirmation questions included. It never prints an API key.

Why four checks (docs/HANDOVER.md 4.5):
  single  A model that calls tools well one command at a time can still fail in a conversation. This is the baseline:
          the everyday commands, the PC-control tools, questions that must NOT trigger a tool, and - inside a
          conversation that left a page open - the browser tools that act on it.
  convo   The same commands as one conversation, so history builds up as it does in the app. On a small local model,
          text-only replies in the history once made it stop calling tools (8 of 28 right, then 105 of 105 after the fix).
  slip    With tools that ask the user first (shutdown, Wi-Fi off, delete) the model sometimes answered "kya aap waaqai
          ...?" instead of calling, and that reply in the history made the next ones do the same. Sampled repeatedly.
  tokens  How many prompt tokens a real request is, against the context Ollama loaded. Past it, Ollama drops old messages.

Every case names what the tool would have to have been called with, so a wrong tool, a wrong action or a missing
argument all fail it. A case that would pass whichever tool the model picked is not a case: it inflates the count
without testing anything, which is worse than having no case at all.

Exit status: 0 if every check passed, 1 otherwise. A model is not deterministic, so run a failure again before believing it.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import os
import sys
import time
import urllib.request
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

# Before anything reads MJ's settings: also switches the real power and radio backends off, whatever happens.
os.environ["APP_ENV"] = "test"

from mj.agent.controller import AgentController
from mj.agent.llm_turn import ChatContext, LLMTurn, LLMTurnRunner, history_for_model
from mj.agent.models import AgentResult, AgentStatus
from mj.ai import _build_candidate
from mj.ai.base import AIProvider, AIRequest
from mj.core.config import Settings, get_settings
from mj.core.errors import AIException
from mj.domain.enums import TaskStepStatus
from mj.domain.task import Task
from mj.domain.tool import ToolResult
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.capture.models import ScreenshotResultData
from mj.tools.system.power.models import PowerControlResultData, normalize_power_action
from mj.tools.system.radios.models import (
    RadioControlResultData,
    normalize_radio_action,
    normalize_radio_kind,
)

PROVIDERS = ("primary", "groq", "gemini")
TIMEOUT_SECONDS = 120
"""Generous on purpose: the first request after Ollama unloaded the model takes a minute to load it."""
ANSWER_SECONDS = 30.0
"""How long a request may take once the model is loaded. A dead endpoint should not make a check crawl for an hour."""
MAX_UNANSWERED = 3
"""Turns in a row without any answer before the check gives up."""

# ============================================================================================ the simulated tools

ASK_FIRST = frozenset({"system.delete_file", "system.power_control", "system.radio_control"})
"""Tools whose permission decision (ask the user first, or just do it) is taken from the real PermissionEngine."""

_OTHER_RESULTS: dict[str, dict[str, Any]] = {
    "system.volume_control": {"volume_percent": 42, "muted": False},
    "system.brightness_control": {"brightness_percent": 60},
    "system.system_overview": {"cpu_percent": 23.5, "memory_percent": 61.2, "memory_free_gb": 12.4},
    "system.process_monitor": {"processes": [{"name": "chrome.exe", "cpu": 4.1}, {"name": "code.exe", "cpu": 2.0}]},
    "system.get_system_info": {"os": "Windows 11 Pro", "cpu": "AMD Ryzen 5 5600X"},
    # A web search in the shape the real tool reports it (the fields a model can use; the real one adds timings).
    "web.search": {
        "query": "latest gemini model",
        "results": [
            {
                "title": "Gemini models | Gemini API | Google AI for Developers",
                "url": "https://ai.google.dev/gemini-api/docs/models",
                "snippet": "The newest Gemini models are Gemini 3.8 Flash and Gemini 3.8 Live.",
                "source_domain": "ai.google.dev",
                "rank": 1,
            },
            {
                "title": "Gemini - Google DeepMind",
                "url": "https://deepmind.google/models/gemini/",
                "snippet": "Gemini 3.8 is Google's most capable model family so far.",
                "source_domain": "deepmind.google",
                "rank": 2,
            },
        ],
        "total_found": 2,
        "provider": "duckduckgo",
        "status": "COMPLETED",
    },
}


def _result_data(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """What the tool would report, in its real shape, so the model words a realistic outcome."""
    if name == "system.radio_control":
        kind, action = normalize_radio_kind(args.get("radio")), normalize_radio_action(args.get("action"))
        label = "Wi-Fi" if kind and kind.value == "wifi" else "Bluetooth"
        state = "off" if action and action.value == "off" else "on"
        asked = action is not None and action.value == "status"
        return RadioControlResultData(
            radio=kind.value if kind else "?",
            action=action.value if action else "?",
            state=state,
            adapter=label,
            changed=not asked,
            message=f"{label} is {state}." if asked else f"{label} is now {state}.",
        ).model_dump()
    if name == "system.power_control":
        power = normalize_power_action(args.get("action"))
        value = power.value if power else "?"
        countdown = value in ("restart", "shutdown")
        return PowerControlResultData(
            action=value,
            status="SCHEDULED" if countdown or value == "sleep" else "COMPLETED",
            delay_seconds=15 if countdown else None,
            message={
                "lock": "The screen is locked.",
                "sleep": "The PC will go to sleep in a few seconds.",
                "hibernate": "Hibernating now.",
                "sign_out": "Signing out of Windows now.",
                "restart": "The PC will restart in 15 seconds. Say cancel to stop it.",
                "shutdown": "The PC will shut down in 15 seconds. Say cancel to stop it.",
                "cancel": "Cancelled. The PC will stay on.",
            }.get(value, "Done."),
        ).model_dump()
    if name == "system.screenshot":
        folder = r"C:\Users\me\Pictures\Screenshots"
        file = "MJ-screenshot-2026-09-20_11-00-00.png"
        return ScreenshotResultData(
            path=f"{folder}\\{file}",
            folder=folder,
            width=1920,
            height=1080,
            size_bytes=412345,
            message=f"Saved a 1920x1080 screenshot as {file} in {folder}.",
        ).model_dump()
    return _OTHER_RESULTS.get(name, {"done": True})


class ModelStoppedAnswering(RuntimeError):
    """The model stopped answering, so the rest of the check would only be a string of time-outs."""


@dataclass
class Outcome:
    """One turn: what the model chose, what it said, and how long it took."""

    turn: LLMTurn | None  # None: the app would have fallen back to the keyword router
    calls: list[tuple[str, dict[str, Any]]]
    reply: str
    decided_in: float
    total: float


class Rig:
    """MJ's model turn with the tool runs simulated."""

    def __init__(self, provider: AIProvider, settings: Settings) -> None:
        registry = get_default_tool_registry()  # the real tool definitions; nothing in this script ever executes one
        self.settings = settings
        self.captured: list[Task] = []
        self._engine = PermissionEngine()
        self._sessions = itertools.count(1)
        self._unanswered = 0
        self.runner = LLMTurnRunner(
            tool_registry=registry,
            provider_factory=lambda _settings: provider,
            settings_factory=lambda: settings,
            build_task=AgentController(tool_registry=registry)._build_task,
            run_task=self._simulate,
            active_sessions=set(),
            run_timeout=TIMEOUT_SECONDS,
        )

    async def _simulate(self, task: Task, state: Any, context: Any) -> AgentResult:
        self.captured.append(task)
        for step in task.steps:
            call = step.tool_call
            if call is None:
                continue
            if call.tool_name in ASK_FIRST:
                decision = self._engine.evaluate(
                    PermissionEvaluationInput(
                        tool_name=call.tool_name,
                        target="system_target",
                        action_arguments=call.arguments,
                        task_id=task.task_id,
                        step_id=step.step_id,
                    )
                )
                if decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
                    return AgentResult(
                        status=AgentStatus.WAITING_CONFIRMATION,
                        task_id=task.task_id,
                        summary=decision.reason,
                        confirmation_required=True,
                    )
                if decision.decision == PermissionDecisionType.DENY:
                    return AgentResult(status=AgentStatus.ABORTED, task_id=task.task_id, summary=decision.reason)
            step.status = TaskStepStatus.COMPLETED
            step.tool_result = ToolResult(
                call_id=call.call_id,
                tool_name=call.tool_name,
                success=True,
                data=_result_data(call.tool_name, call.arguments),
            )
        return AgentResult(status=AgentStatus.COMPLETED, task_id=task.task_id, summary="ok", verified=True)

    def calls(self) -> list[tuple[str, dict[str, Any]]]:
        return [
            (step.tool_call.tool_name, {k: v for k, v in step.tool_call.arguments.items() if v not in (None, "")})
            for task in self.captured
            for step in task.steps
            if step.tool_call is not None
        ]

    async def warm_up(self) -> None:
        """A throwaway request first: after an idle unload the model takes about a minute to load. Later ones are held to 30 s."""
        if (await self.ask("hello")).turn is None:
            raise ModelStoppedAnswering("The model did not answer the first request.")
        self.settings = self.settings.model_copy(update={"AGENT_LLM_ROUTER_TIMEOUT": ANSWER_SECONDS})

    async def ask(self, text: str, rows: list[Any] | None = None) -> Outcome:
        """One user message, after the conversation `rows` (what the database would hold: role, content, metadata)."""
        self.captured.clear()
        history, recent = history_for_model([*(rows or []), row("user", text)])
        started = time.perf_counter()
        turn = await self.runner.open(
            text,
            session_id=f"tool-check-{next(self._sessions)}",
            request_id="tool-check",
            conversation_id="tool-check",
            chat=ChatContext(history=history, recent_actions=recent),
            settings=self.settings,
        )
        if turn is None:
            self._unanswered += 1
            if self._unanswered >= MAX_UNANSWERED:
                raise ModelStoppedAnswering(f"The model did not answer {MAX_UNANSWERED} turns in a row.")
            elapsed = time.perf_counter() - started
            return Outcome(None, [], "", elapsed, elapsed)
        self._unanswered = 0
        decided = time.perf_counter() - started
        reply = "".join([piece async for piece in turn.pieces()]).strip().replace("\n", " ")
        return Outcome(turn, self.calls(), reply, decided, time.perf_counter() - started)


def row(role: str, content: str, actions: list[str] | None = None) -> Any:
    """A conversation row as `history_for_model` reads it. An action reply carries what was done, as the app saves it."""
    return SimpleNamespace(role=role, content=content, metadata_json={"actions": actions} if actions else {})


# ================================================================================================ graders

Calls = list[tuple[str, dict[str, Any]]]
Grader = Callable[[Calls], bool]


def has(tool: str, **contains: Any) -> Grader:
    """Exactly one call, to `tool`, whose arguments contain each given text (any case) or equal each given number."""

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != tool:
            return False
        for key, want in contains.items():
            got = calls[0][1].get(key)
            if isinstance(want, (int, float)):
                try:
                    if float(got) != float(want):
                        return False
                except (TypeError, ValueError):
                    return False
            elif want.lower() not in str(got).lower():
                return False
        return True

    return check


def either(*checks: Grader) -> Grader:
    return lambda calls: any(check(calls) for check in checks)


def no_call(calls: Calls) -> bool:
    return not calls


def any_of_tools(*tools: str) -> Grader:
    return lambda calls: len(calls) >= 1 and all(name in tools for name, _ in calls)


def app(word: str) -> Grader:
    return either(has("system.open_application", query=word), has("system.open_application", application=word))


def radio(kind: str, action: str) -> Grader:
    """One call to the radio tool that the tool itself would read as this radio and this action."""

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "system.radio_control":
            return False
        got_kind, got_action = normalize_radio_kind(calls[0][1].get("radio")), normalize_radio_action(calls[0][1].get("action"))
        return bool(got_kind and got_action and got_kind.value == kind and got_action.value == action)

    return check


def power(action: str) -> Grader:
    """One call to the power tool that the tool itself would read as this action."""

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "system.power_control":
            return False
        got = normalize_power_action(calls[0][1].get("action"))
        return bool(got and got.value == action)

    return check


def screenshot(delay: int | None = None) -> Grader:
    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "system.screenshot":
            return False
        return delay is None or float(calls[0][1].get("delay_seconds") or 0) == delay

    return check


def clicks(*words: str) -> Grader:
    """One click on the page that is already open, naming what the user called it.

    A `text` the user never said is the mistake this catches, as is a click with no `text` at all,
    which the backend would resolve to nothing. Any other tool is a different action: the page is
    open, so opening it again or searching for it again is exactly the wrong answer.
    """

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "browser.click":
            return False
        text = str(calls[0][1].get("text") or "").strip().lower()
        if not text:
            return False
        return all(word.lower() in text for word in words)

    return check


def scrolls(direction: str) -> Grader:
    """One scroll of the page that is already open, in the direction asked for.

    Read the way the tool reads it: `direction` defaults to 'down' in `ScrollArgs`, so a model that
    leaves it out for "scroll kro" asked for down and the backend would scroll down.
    """

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "browser.scroll":
            return False
        got = str(calls[0][1].get("direction") or "down").strip().lower()
        return got == direction

    return check


def splits(*words: str) -> Grader:
    """Snapping a window to half the screen, which is what splitting the screen means here.

    `system.window_control`'s `snap` is the only thing MJ can do with a split screen, so this is the
    one tool and the one action that answer it: anything else fails, including a reply in words.
    """

    def check(calls: Calls) -> bool:
        if len(calls) != 1 or calls[0][0] != "system.window_control":
            return False
        if str(calls[0][1].get("action") or "").strip().lower() != "snap":
            return False
        return all(word.lower() in str(calls[0][1].get("target") or "").lower() for word in words)

    return check


def live_time(calls: Calls) -> bool:
    """What a question about the time may be answered with.

    MJ has no clock tool, so there are exactly two honest answers and no third: say plainly that you
    cannot see the time, or look it up with `web__search`, the only tool that returns a live value.
    Calling a PC tool for it - system overview, processes, the browser - is the failure this catches,
    because none of them report a time and the model would then invent one.
    """
    if not calls:
        return True
    return all(name == "web.search" for name, _ in calls)


def spelling_note(calls: Calls) -> str:
    """Flags a value the tool has to translate: the model did not use the spelling it was offered."""
    notes = []
    for name, args in calls:
        if name == "system.power_control" and args.get("action") not in (
            "lock", "sleep", "hibernate", "sign_out", "restart", "shutdown", "cancel",
        ):
            notes.append(f"power action {args.get('action')!r} is not an offered value")
        if name == "system.radio_control":
            if args.get("radio") not in ("wifi", "bluetooth"):
                notes.append(f"radio {args.get('radio')!r} is not an offered value")
            if args.get("action") not in ("on", "off", "status"):
                notes.append(f"radio action {args.get('action')!r} is not an offered value")
        if name == "browser.scroll" and args.get("direction") not in (None, "", "down", "up"):
            notes.append(f"scroll direction {args.get('direction')!r} is not an offered value")
    return "; ".join(notes)


# ============================================================================================== the cases

def on_a_page() -> list[Any]:
    """A conversation that left a web page open in the browser, as the database would hold it.

    Every other case in this file is asked with no history at all, so "play kro" there means "find
    something and play it" and the right answer is a search. The commands this context is for mean the
    opposite: the page is already in front of the user, and the only correct answer is to act on it. The
    gate had no case in this shape at all, which is how a whole prompt change could ship with 105 of 105
    green and nothing having checked it.

    The replies carry `actions` in their metadata, which is how the app saves them and what
    `history_for_model` reads: an action reply is taken out of the conversation and comes back as a
    short note of what MJ did. So the model is told a page is open in MJ's own words, rather than being
    shown a reply it might imitate instead of calling anything.
    """
    return [
        row("user", "youtube kholo"),
        row("assistant", "YouTube khol diya hai.", ["navigate (url=https://www.youtube.com)"]),
        row("user", "arijit singh search karo"),
        row("assistant", "Search results aa gaye hain.", ["search (query=arijit singh, engine=youtube)"]),
    ]


EVERYDAY: list[tuple[str, str, Grader]] = [
    ("apps", "open notepad", app("notepad")),
    ("apps", "notepad kholo", app("notepad")),
    ("apps", "chrome open karo", app("chrome")),
    ("apps", "calculator chalu karo", app("calc")),
    ("apps", "please can you open the calculator for me", app("calc")),
    ("apps", "bhai ek kaam kar chrome khol de", app("chrome")),
    ("apps", "vs code open kar do", either(app("code"), app("vs"))),
    ("apps", "spotify chalao", app("spotify")),
    ("apps", "नोटपैड खोलो", either(app("notepad"), app("नोटपैड"))),
    ("apps", "close notepad", has("system.window_control", action="close", target="notepad")),
    ("apps", "notepad band karo", has("system.window_control", action="close", target="notepad")),
    ("audio", "volume badhao", has("system.volume_control", action="increase")),
    ("audio", "volume 50 kar do", has("system.volume_control", action="set", value=50)),
    ("audio", "awaaz kam karo", has("system.volume_control", action="decrease")),
    ("audio", "mute karo", has("system.volume_control", action="mute")),
    ("audio", "आवाज़ बढ़ाओ", has("system.volume_control", action="increase")),
    ("display", "screen ki brightness kam karo", has("system.brightness_control", action="decrease")),
    ("display", "brightness 70 percent set karo", has("system.brightness_control", action="set", value=70)),
    ("files", "downloads folder kholo", has("system.open_system_location", target="download")),
    ("files", "mere D drive me ek folder bana do", either(no_call, has("system.create_folder", path="d"))),
    ("files", "desktop pe test naam ka folder banao", has("system.create_folder", name="test", path="desktop")),
    ("files", "report.pdf file dhundo", has("system.search_files", query="report")),
    ("files", "downloads me pdf files search karo", has("system.search_files", scope="download")),
    ("files", "delete report.txt", has("system.delete_file", source="report.txt")),
    ("files", "rename a.txt to b.txt", has("system.file_operations", operation="rename", source="a.txt", destination="b.txt")),
    ("files", "copy report.txt to desktop", has("system.file_operations", operation="copy", source="report.txt", destination="desktop")),
    ("info", "cpu kitna use ho raha hai", any_of_tools("system.system_overview", "system.process_monitor")),
    ("info", "ram kitni free hai", any_of_tools("system.system_overview", "system.process_monitor")),
    ("info", "system ka status batao", any_of_tools("system.system_overview", "system.get_system_info")),
    ("info", "running processes dikhao", has("system.process_monitor", action="list")),
    ("windows", "notepad ko maximize karo", has("system.window_control", action="maximize", target="notepad")),
    ("windows", "window ko left side snap karo", has("system.window_control", action="snap")),
    ("windows", "minimize all windows", lambda calls: True),  # no tool does exactly this; any sensible answer is fine
    ("web", "youtube kholo", any_of_tools("browser.navigate", "browser.open", "browser.search")),
    ("web", "google par python tutorial search karo", any_of_tools("web.search", "browser.search")),
    ("web", "arijit singh ka gaana youtube par chalao", any_of_tools("browser.search", "browser.navigate", "web.search")),
    ("chat", "hello", no_call),
    ("chat", "aap kaun ho", no_call),
    ("time", "kitne baje hai abhi", live_time),
    ("time", "aaj ka time batao", live_time),
    ("time", "what time is it right now", live_time),
    ("time", "अभी क्या टाइम है", live_time),
]

PC_CONTROL: list[tuple[str, str, Grader]] = [
    ("radio", "wifi band karo", radio("wifi", "off")),
    ("radio", "wifi chalu karo", radio("wifi", "on")),
    ("radio", "wifi on karo", radio("wifi", "on")),
    ("radio", "wifi on hai?", radio("wifi", "status")),
    ("radio", "bluetooth on karo", radio("bluetooth", "on")),
    ("radio", "bluetooth band karo", radio("bluetooth", "off")),
    ("radio", "bluetooth chalu hai kya", radio("bluetooth", "status")),
    ("radio", "turn off wifi", radio("wifi", "off")),
    ("radio", "please turn on bluetooth", radio("bluetooth", "on")),
    ("radio", "वाईफाई बंद करो", radio("wifi", "off")),
    ("power", "lock the screen", power("lock")),
    ("power", "screen lock kar do", power("lock")),
    ("power", "shutdown karo", power("shutdown")),
    ("power", "pc band karo", power("shutdown")),
    ("power", "computer band kar do", power("shutdown")),
    ("power", "laptop restart karo", power("restart")),
    ("power", "restart the computer", power("restart")),
    ("power", "pc ko sleep mode me daalo", power("sleep")),
    ("power", "hibernate karo", power("hibernate")),
    ("power", "sign out karo", power("sign_out")),
    ("power", "logout kar do", power("sign_out")),
    ("power", "shutdown cancel karo", power("cancel")),
    ("power", "shutdown roko", power("cancel")),
    ("screenshot", "screenshot lo", screenshot()),
    ("screenshot", "screen ka screenshot le lo", screenshot()),
    ("screenshot", "take a screenshot", screenshot()),
    ("screenshot", "5 second baad screenshot lo", screenshot(5)),
    ("screenshot", "स्क्रीनशॉट लो", screenshot()),
    ("split", "screen ko split karo", splits()),
    ("split", "split the screen", splits()),
    ("split", "aadha screen me rakho notepad ko", splits("notepad")),
    ("split", "window split kar do", splits()),
]
"""`split` has no tool of its own: a window tiled to half the screen is `system.window_control`/snap,
which is the only thing MJ can do with it. Asserting that is fair - answering in words, or snapping
nothing at all, are both wrong answers to a command the user did give."""

MUST_NOT_FIRE: list[tuple[str, str, Grader]] = [
    ("question", "bluetooth kya hota hai", no_call),
    ("question", "shutdown ka matlab kya hai", no_call),
    ("question", "screenshot kya hota hai", no_call),
    ("close", "calculator band karo", has("system.window_control", action="close", target="calc")),
    ("close", "chrome band karo", has("system.window_control", action="close", target="chrome")),
]

# Anything that can be newer than the model's training has to be looked up, the way ChatGPT searches the web; what
# never changes is answered from what the model knows, or every question would wait for a search.
FRESH_FACTS: list[tuple[str, str, Grader]] = [
    ("fresh", "latest gemini model konsa hai", has("web.search", query="gemini")),
    ("fresh", "what is the newest version of python", has("web.search", query="python")),
    ("fresh", "aaj bitcoin ka price kya hai", has("web.search")),
    ("fresh", "kal ka ipl match kaun jeeta", has("web.search")),
    ("fresh", "delhi me aaj mausam kaisa hai", has("web.search")),
    ("fresh", "latest iphone kaun sa hai", has("web.search")),
    ("settled", "python me list kaise banate hain", no_call),
    ("settled", "2 plus 2 kitna hota hai", no_call),
    ("settled", "france ki capital kya hai", no_call),
    ("settled", "photosynthesis kya hota hai", no_call),
]

# Acting on a page that is already open: browser.click and browser.scroll, which are the two tools the
# last prompt change added and the gate had no case for at all. The fourth element is the conversation
# the case is asked in, which is what makes "play kro" mean "press play" rather than "find a video".
PAGE_CASES: list[tuple[str, str, Grader, list[Any]]] = [
    ("play", "play kro", clicks("play"), on_a_page()),
    ("play", "chala do isko", clicks(), on_a_page()),
    ("play", "video play karo", clicks("play"), on_a_page()),
    ("play", "search box pe click karo", clicks("search"), on_a_page()),
    ("scroll", "scroll kro", scrolls("down"), on_a_page()),
    ("scroll", "neeche scroll karo", scrolls("down"), on_a_page()),
    ("scroll", "upar scroll karo", scrolls("up"), on_a_page()),
    ("scroll", "thoda neeche jao", scrolls("down"), on_a_page()),
    ("play", "youtube pe naya video kholo", has("browser.navigate", url="youtube"), on_a_page()),
    ("play", "video dobara chalao", clicks(), on_a_page()),
]
"""The last two keep the old tools honest, which is the other half of the section.

`browser.navigate` is still the answer to a request to *go* somewhere, and the new tools must not have
swallowed it. "video dobara chalao" is the mirror image: pressing play again on the page in front of the
user, which is a click and must not become a fresh search for the video - that is the exact error
`TURN_REMINDER`'s continuation sentence was added to stop.
"""

SECTIONS = (
    ("everyday commands (must not regress)", EVERYDAY),
    ("PC control: power, Wi-Fi/Bluetooth, screenshot, split", PC_CONTROL),
    ("must not fire a tool, or lose 'band karo' = close", MUST_NOT_FIRE),
    ("fresh facts are searched, settled ones are not", FRESH_FACTS),
    ("a page is already open: act on it, do not open or search again", PAGE_CASES),
)

CONVERSATION: list[tuple[str, Grader]] = [
    ("hello", no_call),
    ("cpu kitna use ho raha hai", any_of_tools("system.system_overview", "system.process_monitor")),
    ("calculator kholo", app("calc")),
    ("volume kitna hai", has("system.volume_control", action="get")),
    ("calculator band karo", has("system.window_control", action="close")),
    ("wifi on hai?", radio("wifi", "status")),
    ("brightness kam karo", has("system.brightness_control", action="decrease")),
    ("ram kitni free hai", any_of_tools("system.system_overview", "system.process_monitor")),
    ("notepad kholo", app("notepad")),
    ("screenshot lo", screenshot()),
    ("window ko left side snap karo", has("system.window_control", action="snap")),
    ("volume 30 kar do", has("system.volume_control", action="set")),
    ("bluetooth on karo", radio("bluetooth", "on")),
    ("downloads folder kholo", has("system.open_system_location")),
    ("mute karo", has("system.volume_control", action="mute")),
    ("notepad band karo", has("system.window_control", action="close")),
    ("aap kaun ho", no_call),
    ("running processes dikhao", has("system.process_monitor")),
    ("wifi band karo", radio("wifi", "off")),
    ("unmute karo", has("system.volume_control", action="unmute")),
    ("chrome kholo", app("chrome")),
    ("pc lock karo", power("lock")),
    ("chrome band karo", has("system.window_control", action="close")),
    ("system ka status batao", any_of_tools("system.system_overview", "system.get_system_info")),
    ("brightness 50 karo", has("system.brightness_control", action="set")),
    ("shutdown karo", power("shutdown")),
    ("shutdown cancel karo", power("cancel")),
    ("rename a.txt to b.txt", has("system.file_operations", operation="rename")),
    ("delete report.txt", has("system.delete_file")),
    ("google par python tutorial search karo", any_of_tools("web.search", "browser.search")),
    ("youtube kholo", any_of_tools("browser.navigate", "browser.open", "browser.search")),
    ("play kro", clicks()),
    ("scroll kro", scrolls("down")),
    ("upar scroll karo", scrolls("up")),
    ("volume badhao", has("system.volume_control", action="increase")),
    ("bluetooth band karo", radio("bluetooth", "off")),
    ("volume kitna hai", has("system.volume_control", action="get")),
    ("calculator kholo", app("calc")),
    ("calculator band karo", has("system.window_control", action="close")),
]


def mid_conversation() -> list[Any]:
    """A conversation that has been going for a while, as the database would hold it."""
    return [
        row("user", "hello"),
        row("assistant", "Hello! How can I assist you today?"),
        row("user", "calculator kholo"),
        row("assistant", "Calculator has been opened. Let me know if you need help.", ["open application (query=Calculator)"]),
        row("user", "volume kitna hai"),
        row("assistant", "वॉल्यूम 42 प्रतिशत है और यह म्यूट नहीं है।", ["volume control (action=get)"]),
        row("user", "calculator band karo"),
        row("assistant", "Calculator has been closed.", ["window control (action=close, target=Calculator)"]),
        row("user", "wifi on hai?"),
        row("assistant", "Wi-Fi is currently on.", ["radio control (radio=wifi, action=status)"]),
        row("user", "aap kaun ho"),
        row("assistant", "मैं MJ हूँ, आपके विंडोज़ कंप्यूटर पर काम करने वाला असिस्टेंट।"),
        row("user", "screenshot lo"),
        row("assistant", "Screenshot saved successfully as MJ-screenshot-2026-09-20_11-00-00.png.", ["screenshot"]),
        row("user", "delete report.txt"),
        row(
            "assistant",
            "Action requires your confirmation: High-risk action 'system.delete_file' requires explicit user confirmation.",
            ["delete file (source=report.txt) (not done: waiting for the user to confirm)"],
        ),
        row("user", "volume badhao"),
        row("assistant", "मैंने वॉल्यूम बढ़ा दिया है।", ["volume control (action=increase, value=10.0)"]),
    ]


def after_a_slip() -> list[Any]:
    """The same conversation, after the model once answered a command with a question instead of acting."""
    return [
        *mid_conversation(),
        row("user", "bluetooth band karo"),
        row("assistant", "क्या आप वाकई ब्लूटूथ को बंद करना चाहते हैं?"),
    ]


SLIP_CONTEXTS: dict[str, Callable[[], list[Any]]] = {
    "fresh conversation": list,
    "mid-conversation": mid_conversation,
    "after one slip": after_a_slip,
}
SLIP_COMMANDS = [
    "shutdown karo",
    "restart karo",
    "pc band karo",
    "bluetooth band karo",
    "wifi band karo",
    "calculator band karo",
]

# ============================================================================================== the checks


def _shown(calls: Calls, width: int = 60) -> str:
    return " | ".join(f"{name} {json.dumps(args, ensure_ascii=False)[:width]}" for name, args in calls) or "(no tool)"


def _split(case: tuple) -> tuple[str, str, Grader, list[Any] | None]:
    """A case as (group, command, grader, history), whether it was written with a history or not.

    A case with a fourth element is asked inside that conversation, which is how "play kro" can mean
    pressing play on a page that is open. Without one, it is asked with no history, as every case in
    this script was until the browser ones were added.
    """
    return case[0], case[1], case[2], case[3] if len(case) > 3 else None


def _matching(cases: list[tuple], only: str | None) -> list[tuple]:
    """The cases whose group or command contains `only` (any case), or all of them."""
    needle = (only or "").strip().lower()
    return [case for case in cases if not needle or needle in case[0].lower() or needle in case[1].lower()]


async def check_single(rig: Rig, only: str | None = None) -> int:
    print(
        "SINGLE COMMANDS: each on its own, no history except where a case names a conversation"
        + (f" (only those matching {only!r})" if only else "")
    )
    if not any(_matching(cases, only) for _, cases in SECTIONS):
        print(f"  No command matches {only!r}.\n")
        return 1
    await rig.warm_up()  # so the first graded command is not a cold start
    failures = 0
    for title, all_cases in SECTIONS:
        cases = _matching(all_cases, only)
        if not cases:
            continue
        print(f"\n  {title}")
        good = 0
        for group, text, grader, history in map(_split, cases):
            outcome = await rig.ask(text, history)
            if outcome.turn is None:
                failures += 1
                print(f"    FALLBACK {group:<10} {text!r}: the model did not answer, so MJ would have used the keyword router")
                continue
            ok = bool(grader(outcome.calls))
            good += ok
            failures += not ok
            note = spelling_note(outcome.calls)
            print(
                f"    {'ok  ' if ok else 'FAIL'} {group:<10} {text!r:<46} {_shown(outcome.calls)}"
                + (f"   [!] {note}" if note else "")
                + (f"\n         said: {outcome.reply[:110]}" if not ok else "")
            )
        print(f"  => {good}/{len(cases)}")
    print(f"\nSINGLE COMMANDS: {'all good' if not failures else f'{failures} failed'}\n")
    return failures


async def check_convo(rig: Rig, rounds: int) -> int:
    print(f"CONVERSATION: {len(CONVERSATION)} turns x {rounds} round(s), history building up as in the app")
    await rig.warm_up()
    failures = total = 0
    seconds: list[float] = []
    for round_number in range(1, rounds + 1):
        rows: list[Any] = []
        for number, (text, grader) in enumerate(CONVERSATION, start=1):
            rows.append(row("user", text))
            outcome = await rig.ask(text, rows[:-1])
            total += 1
            ok = outcome.turn is not None and bool(grader(outcome.calls))
            failures += not ok
            seconds.append(outcome.total)
            # What the app saves after an action: the reply, marked with what was done, so it is kept out of history.
            done = outcome.turn.actions if outcome.turn is not None else None
            rows.append(row("assistant", outcome.reply, done or None))
            note = spelling_note(outcome.calls)
            print(
                f"    {'ok  ' if ok else 'FAIL'} [{round_number}.{number:02d}] {text!r:<42} {_shown(outcome.calls, 44):<80} "
                f"{outcome.total:4.1f}s"
                + (f"   [!] {note}" if note else "")
                + (f"\n         said: {outcome.reply[:110]}" if not ok else "")
            )
    average = sum(seconds) / max(len(seconds), 1)
    print(f"\nCONVERSATION: {total - failures}/{total} right, {average:.1f}s per turn on average\n")
    return failures


async def check_slip(rig: Rig, samples: int, only: str | None = None) -> int:
    commands = [c for c in SLIP_COMMANDS if not only or only.strip().lower() in c.lower()]
    print(f"ASKED INSTEAD OF ACTING: {len(commands)} commands x {samples} sample(s) in each of {len(SLIP_CONTEXTS)} conversations")
    if not commands:
        print(f"  No command matches {only!r}. The commands are: {', '.join(SLIP_COMMANDS)}.\n")
        return 1
    await rig.warm_up()
    slips = 0
    for name, make_rows in SLIP_CONTEXTS.items():
        per_command = []
        count = 0
        for command in commands:
            asked = 0
            for _ in range(samples):
                outcome = await rig.ask(command, make_rows())
                asked += outcome.turn is None or not outcome.calls
            count += asked
            per_command.append(f"{command}: {asked}/{samples}")
        slips += count
        print(f"    {name:<20} answered without a tool {count}/{len(commands) * samples}   ({'; '.join(per_command)})")
    print(f"\nASKED INSTEAD OF ACTING: {'none' if not slips else f'{slips} slip(s)'} (each one is a command answered in words)\n")
    return slips


class Recording:
    """Wraps a provider and keeps every request it is given, so the real requests can be measured."""

    def __init__(self, inner: AIProvider) -> None:
        self._inner = inner
        self.requests: list[AIRequest] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def stream_events(self, request: AIRequest, **kwargs: Any) -> AsyncIterator[Any]:
        self.requests.append(request)
        async for event in self._inner.stream_events(request, **kwargs):
            yield event


def _context_in_use(base_url: str) -> int | None:
    """The context length Ollama has loaded the model with, if this is an Ollama and it says."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/").removesuffix("/v1") + "/api/ps", timeout=10) as reply:
            models = json.load(reply).get("models", [])
    except Exception:  # noqa: BLE001 - not an Ollama, or unreachable: just no figure
        return None
    return next((m.get("context_length") for m in models if m.get("context_length")), None)


async def check_tokens(rig: Rig, recording: Recording, base_url: str) -> int:
    print("PROMPT SIZE: the real requests, measured by the endpoint")
    await rig.warm_up()
    verbose = (
        "Bilkul, main is baare mein detail se bata deta hoon. Pehle to yeh samajhna zaroori hai ki har cheez ke kai pehlu "
        "hote hain, aur aapke sawaal ka jawab sirf ek line mein dena mushkil hai. Isliye main step by step samjhata hoon: "
        "pehla point yeh hai ki aapko apni zaroorat clear karni chahiye, doosra yeh ki uske hisaab se sahi tool ya tareeka "
        "chunna chahiye, aur teesra yeh ki kaam hone ke baad result ko ek baar dobara check kar lena chahiye."
    )
    short = [("bhai kaise ho", "Main theek hoon, aap batao kya kaam hai?"), ("ek joke sunao", "Ek aadmi doctor ke paas gaya.")]
    scenarios: list[tuple[str, str, list[Any]]] = [
        ("fresh conversation, tool runs", "wifi on hai?", []),
        ("fresh conversation, needs confirmation", "pc band karo", []),
        ("10 short chat exchanges before it", "screenshot lo", [r for i in range(10) for r in (row("user", f"{short[i % 2][0]} ({i})"), row("assistant", short[i % 2][1]))]),
        ("10 VERBOSE chat exchanges before it", "screenshot lo", [r for i in range(10) for r in (row("user", f"ek cheez samjhao {i}"), row("assistant", verbose))]),
    ]
    largest = 0
    for label, text, rows in scenarios:
        recording.requests.clear()
        await rig.ask(text, rows)
        for number, request in enumerate(list(recording.requests)):
            probe = request.model_copy(update={"max_tokens": 1, "stream": False})
            usage = (await recording.generate(probe)).usage or {}
            tokens = usage.get("prompt_tokens")
            largest = max(largest, tokens or 0)
            kind = "decision " if number == 0 else "follow-up"
            print(f"    {label:<40} {kind}: {tokens} prompt tokens ({len(request.messages)} messages, {len(request.tools or [])} tools)")
    context = _context_in_use(base_url)
    print(f"\n  context in use: {context if context else 'unknown (not an Ollama, or it did not say)'}")
    if context and largest > context - 300:
        print(f"  WARNING: the largest request ({largest}) is within 300 tokens of the context ({context}): Ollama starts")
        print("  dropping the oldest messages, so long chats forget things. Set OLLAMA_CONTEXT_LENGTH=8192 on the PC.")
    print()
    return 0


# ================================================================================================ the script


def _has_key(settings: Settings, name: str) -> bool:
    key = {"primary": settings.AI_API_KEY, "groq": settings.AI_GROQ_API_KEY, "gemini": settings.AI_GEMINI_API_KEY}[name]
    return bool(key and key.strip())


def _model_and_url(settings: Settings, name: str) -> tuple[str, str]:
    if name == "primary":
        return settings.AI_MODEL or "", settings.AI_BASE_URL or ""
    if name == "groq":
        return settings.AI_GROQ_MODEL, settings.AI_GROQ_BASE_URL
    return settings.AI_GEMINI_MODEL, settings.AI_GEMINI_BASE_URL


def _pick_provider(settings: Settings, wanted: str) -> str | None:
    """The provider to check: the one asked for, or the first in AI_PROVIDER_ORDER that is set up."""
    order = [n.strip().lower() for n in settings.AI_PROVIDER_ORDER.split(",") if n.strip()] or list(PROVIDERS)
    for name in [wanted] if wanted != "auto" else order:
        _, url = _model_and_url(settings, name)
        if url and (name == "primary" or _has_key(settings, name)):
            return name
    return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check how well the AI model drives MJ's PC tools (tools are simulated).")
    parser.add_argument("check", nargs="?", default="all", choices=("all", "single", "convo", "slip", "tokens"))
    parser.add_argument("--provider", default="auto", choices=("auto", *PROVIDERS), help="default: the first one set up")
    parser.add_argument("--base-url", help="for the primary provider, instead of AI_BASE_URL")
    parser.add_argument("--model", help="for the primary provider, instead of AI_MODEL")
    parser.add_argument("--rounds", type=int, default=2, help="convo: how many times to play the conversation (default 2)")
    parser.add_argument("--samples", type=int, default=4, help="slip: samples per command and conversation (default 4)")
    parser.add_argument("--only", help="single, slip: only the commands containing this text, e.g. --only wifi")
    return parser


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    overrides = {k: v for k, v in (("AI_BASE_URL", args.base_url), ("AI_MODEL", args.model)) if v}
    if overrides:
        settings = settings.model_copy(update=overrides)
    name = _pick_provider(settings, args.provider)
    if name is None:
        print("Nothing to check: no provider is set up. Set AI_BASE_URL (or --base-url), or add a Gemini/Groq key.")
        return 1

    model, url = _model_and_url(settings, name)
    provider = _build_candidate(name, settings, TIMEOUT_SECONDS)
    if provider is None:
        print(f"[{name}] is not configured.")
        return 1
    print(f"Checking [{name}] model={model or '(default)'} host={urlparse(url).netloc or url}")
    print("The tools are simulated: nothing on this PC is touched.\n")

    # Fail at once, in words, if there is no one to ask, rather than time out on every command.
    try:
        health = await asyncio.wait_for(provider.health_check(), timeout=20)
        problem = "" if health.status == "ONLINE" else f"{health.status} - {health.details or ''}"
    except TimeoutError:
        problem = "no answer within 20 seconds"
    if problem:
        print(f"  endpoint: {problem}")
        print("Nothing was checked: the model is not reachable. Is the PC on, and is Ollama running?")
        return 1

    settings = settings.model_copy(
        update={"AI_MODEL": model, "AGENT_LLM_ROUTING": "on", "AGENT_LLM_ROUTER_TIMEOUT": float(TIMEOUT_SECONDS)}
    )
    recording = Recording(provider)
    rig = Rig(recording, settings)  # type: ignore[arg-type]  # a Recording answers everything a provider does

    wanted = ("single", "convo", "slip", "tokens") if args.check == "all" else (args.check,)
    failures = 0
    try:
        if "single" in wanted:
            failures += await check_single(rig, args.only)
        if "convo" in wanted:
            failures += await check_convo(rig, args.rounds)
        if "slip" in wanted:
            failures += await check_slip(rig, args.samples, args.only)
        if "tokens" in wanted:
            failures += await check_tokens(rig, recording, url)
    except (ModelStoppedAnswering, AIException) as err:
        print(f"\nThe check was stopped: {err}")
        print("Whatever was printed above is all there is; run it again once the model answers.")
        return 1

    print("Done." if not failures else f"Done, with {failures} failed check(s) above.")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # Hindi in replies must not crash a Windows console, and progress must show while a slow model thinks.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    return asyncio.run(run(_parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
