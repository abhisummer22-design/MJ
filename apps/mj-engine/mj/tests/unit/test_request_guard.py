"""Input that is not a request must never reach a tool.

RCA of the bug this file locks down: a user sent MJ "df" and MJ launched Notepad. The only length
validation in the NLP layer was `NormalizedInput.raw_text`'s `min_length=1`, so a two-character
mistyped key was as acceptable as a sentence, and `LLMTurnRunner.open` handed the model a
19-tool catalogue for it - a model will find something to call for almost any input. MJ had already
told the same user that "S", "a", "h", "sdf", "asd", "hlw", "HLE" and "hhl" were not requests, and
then acted on the next one anyway.

So the tests come in pairs. For every string that must be refused there is a test that the model is
never even asked and no tool runs; for every short string that must keep working there is a test
that the model *is* asked and its call *is* dispatched. A guard that only had the first half would
pass by refusing everything, which is why the second half is here.

The model is scripted (no network) and every controller is built with mock tools, so nothing in this
file can touch the machine it runs on. The last section walks MJ's own vocabulary dictionaries to
prove the guard refuses no word the router knows.
"""

import unicodedata
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import pytest

from mj.agent import AgentController, AgentPolicyConfig
from mj.agent.models import AgentStatus
from mj.ai.base import AIToolCall, TextDelta, ToolCallsReady
from mj.context import ContextManager
from mj.decision.router import DecisionRouter
from mj.entities import EntityService
from mj.entities.normalizer import EntityNormalizer
from mj.nlp.constants import (
    CONVERSATIONAL_PHRASES,
    EN_COMMAND_VERBS,
    EN_QUESTION_STARTERS,
    HI_COMMAND_MARKERS,
    HI_QUESTION_MARKERS,
    HINGLISH_VOCABULARY,
)
from mj.nlp.request_guard import (
    MIN_REQUEST_CHARACTERS,
    NOT_A_REQUEST_REPLY,
    is_meaningful_request,
)
from mj.nlp.service import NLPService
from mj.reasoning.engine import ReasoningEngine
from mj.reasoning.models import ReasoningInput

# Reused rather than rebuilt: the scripted model, the mock tools, the runner harness and the
# websocket client come from the model-turn tests, so "still dispatches" means the real planner,
# the real executor and the real /ws route.
from mj.tests.unit.test_llm_turn import FakeProvider, Harness, call
from mj.tests.unit.test_llm_turn import text as model_says
from mj.tests.unit.test_ws_llm_turn import MockOpenApp, chat, make_client
from mj.tools.registry import ToolRegistry
from mj.working_context import WorkingContextManager

# ==========================================
# The strings from the live session
# ==========================================

# "S", "a", "h", "df", "sdf", "asd", "hlw", "HLE", "ssss" and "hhl" - everything MJ answered with
# "please write a full sentence", and then, for "df", opened Notepad anyway.
#
# "hlw" has been moved out: it is a greeting, not noise. The lecture said so at the time - it listed
# "hlw" beside "sdf" and "df" - but `mj/memory/policy.py` has always treated it as casual chat, and
# someone typing it three times was told three times they had not made a request. It stays listed here
# because the history matters, but it is no longer asserted to be refused.
LIVE_SESSION_NOISE = ["S", "a", "h", "df", "sdf", "asd", "HLE", "ssss", "hhl"]


@pytest.mark.parametrize("text", LIVE_SESSION_NOISE)
def test_the_strings_from_the_live_session_are_not_requests(text: str):
    assert is_meaningful_request(text) is False


@pytest.mark.parametrize("text", ["hlw", "HLW", "hlw "])
def test_a_bare_hlw_is_a_greeting_and_not_nonsense(text: str):
    """The live session listed "hlw" beside "sdf" and "df". It is not the same thing.

    `mj/memory/policy.py` has always treated it as casual chat. This guard refused it anyway, because
    it reads its own vocabulary - and "hlw" was not in it. A greeting answered with "I did not catch
    a request in that" three times in a row is the bug this pins.
    """
    assert is_meaningful_request(text.strip()) is True


@pytest.mark.parametrize("text", LIVE_SESSION_NOISE)
@pytest.mark.asyncio
async def test_a_meaningless_message_never_reaches_the_model_turn(text: str):
    """No turn is opened, so the tool catalogue is never even built, let alone used.

    A model handed a tool list will call something for almost any input at all; the only reliable
    way to keep it away from one is not to send the question. `runner.open` rather than
    `Harness.open`, which also registers an event listener this path has no turn to unregister for.
    """
    provider = FakeProvider([call("system__open_application", query="notepad")], model_says("Notepad khul gaya."))
    harness = Harness(provider)

    assert harness.runner.is_enabled(harness.settings) is True  # the model path is otherwise usable
    turn = await harness.runner.open(
        text, session_id=f"noise-{abs(hash(text))}", request_id="req-1", conversation_id="conv-1"
    )

    assert turn is None
    assert provider.requests == [], "the model was asked about input that is not a request"
    assert harness.tasks == []


# "hlw" was in this list and was wrong: it is a Hinglish greeting, and `mj/memory/policy.py`
# already treats it as one in CASUAL_CHAT_PATTERNS. Someone typing it three times was told three
# times that they had not made a request. The two modules contradicted each other.
@pytest.mark.parametrize("text", ["df", "sdf", "asd", "HLE", "hhl", "ssss"])
@pytest.mark.asyncio
async def test_a_meaningless_message_never_plans_a_task(text: str):
    """The agent path plans nothing, and the one registered tool does not run."""
    result, tool = await run_through_agent(text)

    assert tool.executed == [], f"a tool ran for {text!r}"
    assert result.status == AgentStatus.WAITING_USER
    assert result.task_id is None
    assert result.summary == NOT_A_REQUEST_REPLY


def test_the_refusal_is_one_line():
    """The lecture it replaces ran to several lines, and repeated across the session."""
    assert "\n" not in NOT_A_REQUEST_REPLY
    assert len(NOT_A_REQUEST_REPLY.split()) <= 15


# ==========================================
# What the guard refuses, and why
# ==========================================


def test_one_keystroke_is_never_a_request():
    """Stated in code rather than left to the vocabulary, so it cannot quietly stop being true."""
    for text in "abcdefghijklmnopqrstuvwxyzABCZ":
        assert is_meaningful_request(text) is False, text


def test_a_held_down_key_is_not_a_word():
    """Long enough for the length rule to wave it through, and still not a request.

    Letters only: a run of digits is a number, which `_NUMBER` accepts first and correctly.
    """
    for text in ["ssss", "hhhh", "aaaaaa", "xxxxx", "eeee", "nnnnn"]:
        assert is_meaningful_request(text) is False, text


def test_a_number_is_always_meaningful():
    for text in ["5", "30", "5.5", "10%", "-3", "100"]:
        assert is_meaningful_request(text) is True, text


def test_a_typo_of_a_known_word_is_a_miss_and_not_a_guess():
    """Near misses of words MJ knows are refused, never completed to the word they resemble.

    There is no edit distance anywhere in `mj.nlp.request_guard`, and this is the test that says so:
    if a fuzzy match were added to "rescue" these, every one of them would start reaching a tool.
    """
    for typo, intended in [("cm", "cmd"), ("chm", "cmd"), ("ro", "rok"), ("kaa", "kam"),
                           ("nai", "nahi"), ("yse", "yes"), ("noo", "no")]:
        assert is_meaningful_request(intended) is True, intended
        assert is_meaningful_request(typo) is False, typo

    # "hlw" used to be asserted here as a near miss for "how". It is not: it is a greeting, and a
    # bare "hlw" with no sentence is someone saying hello. Refusing it was the bug, not the intent.
    assert is_meaningful_request("hlw") is True
    assert is_meaningful_request("how") is True


def test_punctuation_alone_is_left_to_the_model():
    """No word to judge, so nothing to refuse - the model answers as it does today."""
    for text in ["!", "?", "...", ":-)", "??"]:
        assert is_meaningful_request(text) is True, text


def test_a_short_phrase_is_a_request_even_when_every_word_is_short():
    for text in ["ha ji", "run it", "a b", "ok na", "ls -la", "xy z", "ab cd"]:
        assert is_meaningful_request(text) is True, text


def test_a_long_word_is_a_request_whatever_it_is():
    """Length is the whole test above four characters: nonsense that long is a typo, not a fault."""
    for text in ["asdfgh", "qwerty", "xkcd", "zxcvbn", "hjkl;:", "a1b2c3"]:
        assert is_meaningful_request(text) is True, text


def test_a_short_word_in_a_script_the_router_has_no_words_for_is_left_alone():
    """Cyrillic and Japanese: MJ has no vocabulary for them, so refusing would be guessing.

    The one-keystroke rule is the exception, and it is script-blind on purpose - "の" is as much a
    single key press as "a", and nothing in any of these scripts asks for something in one.
    """
    for text in ["да", "やあ", "東京"]:
        assert is_meaningful_request(text) is True, text


def test_nothing_at_all_is_not_a_request():
    for text in [None, "", "   ", "\t\n"]:
        assert is_meaningful_request(text) is False, text


def test_punctuation_does_not_make_a_noise_string_longer():
    for text in ["df?", "df!!!", " df ", "DF"]:
        assert is_meaningful_request(text) is False, text


# ==========================================
# What the guard must not break
# ==========================================

# These must all still work after the change, grouped by where each one's meaning comes from.
SHORT_MEANINGFUL_INPUTS = [
    # answers to a question - a closed class, meaningful however short
    "ok", "okay", "yes", "yeah", "yep", "sure", "no", "nah", "nope",
    # Hinglish and Devanagari answers to a question
    "ha", "haa", "haan", "han", "na", "nahi", "nhi", "ho", "mat",
    "हाँ", "हां", "ना", "नहीं", "मत", "जी", "ठीक",
    # greetings and politeness, the short end of CONVERSATIONAL_PHRASES
    "hi", "hey", "bye",
    # the only three-letter entry in APP_MAP
    "cmd",
    # the short words of HINGLISH_VOCABULARY
    "kam", "rok", "kar", "aaj", "kal", "hai", "tha", "thi", "the", "kya", "kyu", "kab",
    # Devanagari command and question markers
    "कर", "करो", "रोक", "बंद", "खोल", "कब", "कौन",
    # short English verbs and question words
    "set", "run", "am", "are", "can", "did", "do", "had", "has", "how", "is", "was", "who", "why",
    # the increase/decrease words `_resolve_tool_and_args` reads for volume and brightness
    "up", "down",
    # shell-style words the router does not route, kept working so they still reach the model
    "ls", "dir", "cd", "pwd", "rm", "cp", "mv", "cat", "echo", "exit", "quit", "help",
    # a bare number is a volume or a brightness level
    "30", "5.5", "10%",
]


@pytest.mark.parametrize("text", SHORT_MEANINGFUL_INPUTS)
def test_a_short_meaningful_input_is_a_request(text: str):
    assert is_meaningful_request(text) is True


@pytest.mark.parametrize("text", SHORT_MEANINGFUL_INPUTS)
@pytest.mark.asyncio
async def test_a_short_meaningful_input_still_reaches_the_tool(text: str):
    """The other half of the pair: the guard is asked, says yes, and the model's call still runs.

    Without this a guard that refused everything would pass every test above it.
    """
    provider = FakeProvider([call("system__volume_control", action="get")], model_says("Volume 30%."))
    harness = Harness(provider)

    reply, turn = await harness.run(text, session=f"short-{abs(hash(text))}")

    assert turn.used_tools is True, text
    assert harness.tasks, f"nothing was dispatched for {text!r}"
    steps = [step for task in harness.tasks for step in task.steps]
    assert [step.tool_call.tool_name for step in steps if step.tool_call] == ["system.volume_control"]
    assert all(step.tool_result is not None and step.tool_result.success for step in steps), text
    assert reply


@pytest.mark.parametrize("text", ["volume", "awaaz", "mute", "brightness", "roshni", "volume badhao"])
@pytest.mark.asyncio
async def test_a_volume_or_brightness_command_still_resolves_its_tool(text: str):
    """The keyword router's own resolution, which the guard never sits in front of."""
    tool, _args = await resolve_through_keyword_router(text)

    assert tool is not None, f"{text!r} no longer resolves to a tool"


@pytest.mark.asyncio
async def test_which_short_commands_really_dispatch_is_measured_not_assumed():
    """The one short word that reaches a tool, and the two famous ones that reach nothing.

    "cmd" is the only entry of three characters or fewer that dispatches: it is an app name, the
    entity extractor turns it into an APPLICATION entity, and the router launches Command Prompt.
    `ls` and `dir` reach no tool at all - the router has no rule for them - which is why the guard
    leaves them alone rather than quietly becoming the thing that refuses them.
    """
    assert (await resolve_through_keyword_router("cmd"))[0] == "system.open_application"
    assert (await resolve_through_keyword_router("ls"))[0] is None
    assert (await resolve_through_keyword_router("dir"))[0] is None


@pytest.mark.asyncio
async def test_naming_a_short_app_still_launches_it():
    """A short but real request, all the way through the agent to a mock tool."""
    result, tool = await run_through_agent("cmd")

    assert tool.executed, "'cmd' stopped launching the command prompt"
    assert result.status == AgentStatus.COMPLETED


# ==========================================
# The vocabulary invariant
# ==========================================

_ROUTER_DICTIONARIES = {
    "CONVERSATIONAL_PHRASES": CONVERSATIONAL_PHRASES,
    "EN_COMMAND_VERBS": EN_COMMAND_VERBS,
    "EN_QUESTION_STARTERS": EN_QUESTION_STARTERS,
    "HI_COMMAND_MARKERS": HI_COMMAND_MARKERS,
    "HI_QUESTION_MARKERS": HI_QUESTION_MARKERS,
    "HINGLISH_VOCABULARY": HINGLISH_VOCABULARY,
    "APP_MAP": EntityNormalizer.APP_MAP,
    "WEBSITE_MAP": EntityNormalizer.WEBSITE_MAP,
    "FOLDER_MAP": EntityNormalizer.FOLDER_MAP,
}


def _typed_length(word: str) -> int:
    """The guard's own count of what a person typed: letters, digits and combining marks."""
    return sum(
        1
        for char in unicodedata.normalize("NFKC", word)
        if char.isalnum() or unicodedata.category(char) in {"Mn", "Mc", "Me"}
    )


def test_no_word_the_router_knows_is_refused_by_the_guard():
    """Walk the real dictionaries: every entry short enough to need recognition is recognised.

    This is what keeps the guard from drifting out of step with the router. The guard reads these
    same dictionaries, so a word added to `HINGLISH_VOCABULARY` tomorrow is recognised tomorrow, and
    one that is two characters long cannot start being refused by accident.
    """
    refused = [
        f"{name}:{word}"
        for name, dictionary in _ROUTER_DICTIONARIES.items()
        for word in sorted(dictionary)
        if _typed_length(word) < MIN_REQUEST_CHARACTERS and not is_meaningful_request(word)
    ]

    assert refused == []


def test_the_short_router_vocabulary_is_not_empty():
    """Guards the test above: a dictionary that silently emptied would make it pass for free."""
    short = [w for d in _ROUTER_DICTIONARIES.values() for w in d if _typed_length(w) < MIN_REQUEST_CHARACTERS]

    assert len(short) > 30
    assert {"hi", "cmd", "kam", "kar", "rok", "aaj", "kya", "set", "run"} <= set(short)


# ==========================================
# End to end, over the socket
# ==========================================


def test_a_meaningless_message_over_the_socket_opens_nothing_and_answers_in_one_line():
    """The reported bug, through the real /ws route.

    The model here is the worst case that could produce the report: it answers *every* message with
    a call to open Notepad. If anything still reaches it, Notepad opens.
    """
    tool = MockOpenApp()
    registry = ToolRegistry()
    registry.register(tool)
    controller = AgentController(tool_registry=registry, policy_config=AgentPolicyConfig())
    asked: list[Any] = []
    client, token = make_client(APP_NAME="MJ-WS-GUARD")

    async def always_opens_notepad(request: Any, **kwargs: Any) -> AsyncIterator[Any]:
        asked.append(request)
        yield ToolCallsReady([AIToolCall(id="c1", name="system__open_application", arguments={"query": "notepad"})])

    with (
        patch("mj.agent.controller._default_agent_controller", controller),
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=always_opens_notepad),
        patch(
            "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream",
            side_effect=AssertionError("the plain stream must not be used either"),
        ),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "df", session_id="sess-noise")

    assert asked == [], "the model was asked to act on 'df'"
    assert tool.executed == [], "Notepad was opened by 'df'"
    assert [m["content"] for m in messages if m.get("type") == "TEXT_DELTA"] == [NOT_A_REQUEST_REPLY]
    assert messages[-1]["type"] == "RESPONSE_COMPLETE"


def test_a_meaningful_short_message_over_the_socket_still_reaches_its_tool():
    """The same route, same hostile model, and a real request: the tool runs, as it did before."""
    tool = MockOpenApp()
    registry = ToolRegistry()
    registry.register(tool)
    controller = AgentController(tool_registry=registry, policy_config=AgentPolicyConfig())
    asked: list[Any] = []
    client, token = make_client(APP_NAME="MJ-WS-GUARD-OK")

    async def opens_notepad(request: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """One tool call, then the model's own words - the shape of a real turn."""
        asked.append(request)
        if len(asked) == 1:
            yield ToolCallsReady(
                [AIToolCall(id="c1", name="system__open_application", arguments={"query": "notepad"})]
            )
        else:
            yield TextDelta("Notepad khul gaya hai, ready to use.")

    with (
        patch("mj.agent.controller._default_agent_controller", controller),
        patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.stream_events", side_effect=opens_notepad),
        client,
        client.websocket_connect(f"/ws?token={token}") as ws,
    ):
        messages = chat(ws, "ok", session_id="sess-short-ok")

    assert asked, "'ok' never reached the model"
    assert tool.executed, "'ok' never opened the app"
    assert "Notepad khul gaya" in "".join(m["content"] for m in messages if m.get("type") == "TEXT_DELTA")
    assert messages[-1]["type"] == "RESPONSE_COMPLETE"


# ==========================================
# Helpers
# ==========================================


async def run_through_agent(text: str) -> tuple[Any, MockOpenApp]:
    """`AgentController.handle_user_request` with a single mock tool, so nothing real can run."""
    tool = MockOpenApp()
    registry = ToolRegistry()
    registry.register(tool)
    controller = AgentController(tool_registry=registry, policy_config=AgentPolicyConfig())
    result = await controller.handle_user_request(user_input=text, session_id=f"guard-{abs(hash(text))}")
    return result, tool


async def resolve_through_keyword_router(text: str) -> tuple[str | None, dict[str, Any]]:
    """The real NLP -> entities -> reasoning -> router -> tool-resolution chain, minus execution.

    Built by hand rather than through `handle_user_request` so no tool runs: this is about which
    tool the router *picks*, which is a pure function of the text.
    """
    nlp, entities = NLPService(), EntityService()
    ctx, working = ContextManager(), WorkingContextManager()
    controller = AgentController()
    session = f"guard-kw-{abs(hash(text))}"

    normalized = nlp.normalize(raw_text=text, session_id=session)
    conv_ctx, refs = ctx.record_user_turn(session_id=session, normalized_input=normalized)
    resolved = entities.resolve_request(normalized_input=normalized, context=conv_ctx, references=refs)
    working_context = working.update(
        session_id=session, resolved_request=resolved, conversation_context=conv_ctx
    )
    reasoning_input = ReasoningInput(
        normalized_input=normalized, working_context=working_context, resolved_request=resolved
    )
    decision = await ReasoningEngine().reason(reasoning_input)
    route = DecisionRouter().route(decision, reasoning_input)
    return controller._resolve_tool_and_args(route, resolved, normalized.normalized_text)
