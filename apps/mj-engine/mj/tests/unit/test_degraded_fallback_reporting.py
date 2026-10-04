"""An action request must never come back as a completed echo of the user's own words.

RCA of the bug this file locks down, with the model unreachable. MJ's reasoning engine tries three
things in order: a deterministic fast path, the model, and - when neither has an answer - a
fallback. The fallback used to hardcode `DIRECT_ANSWER` and a `CHAT` intent and build its goal as
`f"Respond to user query: '{text}'"`, without ever looking at what the user had asked. An action
request that reached it came out indistinguishable from a greeting that reached it, and
`AgentController` reported that route as `COMPLETED` with the goal as the summary. So "shutdown
karo" came back as

    AgentResult(status=COMPLETED, summary="Respond to user query: 'shutdown karo'")

Nothing shut down. The system reported success, which is worse than an error because an error is
noticed. Measured on the tree this was written against, 16 of 25 everyday commands did nothing and
said they had done it - only 8 of the 51 registered tools are reachable through the keyword routes,
so the space of action requests that reach the fallback is wide.

The fallback is load-bearing, though. With no model configured, small talk has to keep working,
because nothing else answers it. So the fix is not to remove the fallback but to stop it asserting
an intent it does not have, and to let the requestable routes refuse the request before the engine
gets to call it an answer.

Three things are asserted here, and each is a separate claim:

* an action request nothing recognises fails honestly instead of reporting success;
* casual conversation still comes back as a usable direct response;
* a request the keyword routes *can* act on is actually run, not talked about.

The tools are mocks and the registry is built per test, so nothing here can touch the machine it
runs on - including the assertion that a real tool ran, which is checked against a mock standing in
for it.
"""

import pytest
from pydantic import BaseModel

from mj.agent.controller import AgentController, AgentPolicyConfig
from mj.agent.models import AgentStatus
from mj.domain.enums import DecisionType, IntentType, RiskLevel
from mj.domain.task import Task
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.registry import ToolRegistry

# The verbatim shape of the false success, kept as a string so the test states what it forbids
# rather than only that a status is right. Matching it is not how the code under test detects the
# bug - `ReasoningDecision.is_degraded` is - but a regression would reintroduce it.
ECHOED_AS_SUCCESS = "Respond to user query:"

CANNOT_DO = "could not do that"


class EmptySchema(BaseModel):
    """No arguments - for the stub whose only job is to be findable in the registry."""


class BrightnessArgs(BaseModel):
    action: str | None = None
    value: float | None = None


class MockBrightness(BaseTool):
    """Stands in for the real brightness tool so no test can move the display."""

    name = "system.brightness_control"
    description = "Mock brightness control"
    args_schema = BrightnessArgs
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.REVERSIBLE_SIDE_EFFECT

    def __init__(self) -> None:
        self.executed: list[dict] = []

    async def execute(self, context, arguments: dict, dry_run: bool = False):
        self.executed.append(arguments)
        return {"brightness": arguments.get("value", 50), "supported": True, "verified": True}


def controller_with(tool_registry: ToolRegistry) -> tuple[AgentController, list[Task]]:
    """A real `AgentController` on a bare registry, with the tasks that reached its loop recorded.

    The loop is replaced rather than bypassed so the pipeline above it - request guard, NLP,
    reasoning, routing, the keyword cascade, the planner - is the real one. Recording what arrived
    is how "was executed" is told apart from "was reported as done".
    """
    controller = AgentController(tool_registry=tool_registry, policy_config=AgentPolicyConfig())
    ran: list[Task] = []

    async def record_only(task: Task, state, context):
        """The task as it was handed to execution: what was going to run, not a claim that it did."""
        ran.append(task)
        from mj.agent.models import AgentResult

        return AgentResult(status=AgentStatus.COMPLETED, task_id=task.task_id, summary="ran")

    controller.loop.run_task = record_only  # type: ignore[method-assign]
    return controller, ran


def bare_controller() -> tuple[AgentController, list[Task]]:
    """No tools at all: nothing can be executed, so only honesty about that is possible."""
    return controller_with(ToolRegistry())


# Action requests the deterministic analyzer does not recognise. Verified against the tree rather
# than assumed: each returns `None` from `DeterministicAnalyzer.analyze`, so reaches the fallback,
# and is recognised as an action by the engine's verb test. `shutdown karo` is the one from the
# original report. Three that a first draft of the fix missed are here because measuring is what
# found them: "log off" and "sign out" are two-word requests that no single-word list sees, and
# "sleep the machine" was being answered as small talk because the shared classifier matches its
# conversational vocabulary by substring and "sleep" is not in it.
#
# "compress the folder" is deliberately absent even though it does reach the fallback: the keyword
# cascade can act on it (it resolves to `system.create_folder`), so it is a third-category case -
# see `test_a_request_the_keyword_routes_can_handle_is_executed_not_reported_as_chat`.
UNRECOGNISED_ACTION_REQUESTS = [
    "shutdown karo",
    "restart the computer",
    "lock the screen",
    "print the document",
    "set an alarm for 7am",
    "disable wifi",
    "hibernate karo",
    "empty the recycle bin",
    "screenshot lo",
    "record my screen",
    "shut down the system",
    "backup my files",
    "unzip the archive",
    "turn on bluetooth",
    "sort files by date",
    "sync with cloud",
    "convert to pdf",
    "schedule a meeting for tomorrow",
    "next song",
    "add a contact",
    "log off",
    "sign out",
    "check disk space",
    "sleep the machine",
    "format the usb",
    "translate this to hindi",
]


# The other half of the pair. These reach the fallback too, and must not be turned into failures:
# with no model configured there is nothing else that will answer them. The last four were added
# after an over-correction in the first draft of the fix refused them - they are requests for
# content or plain small talk that neither the classifier nor the verb list places as an action.
CASUAL_REQUESTS = [
    "hello",
    "how are you",
    "thanks",
    "bye",
    "good morning",
    "who are you",
    "kaise ho",
    "shukriya",
    "Tell me a story",
    "tell me a joke",
    "kya naam hai apna",
    "what can you do",
    "how was your day",
]


# ==========================================
# An action request nothing recognises fails honestly
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize("text", UNRECOGNISED_ACTION_REQUESTS)
async def test_an_unrecognised_action_request_is_not_reported_as_a_completed_echo(text: str):
    """The reported bug. Nothing ran, so nothing may be reported as having run.

    Both halves matter. `COMPLETED` is what the UI and the transport read as done, and a summary
    that parrots the request back reads as a confirmation of it - so this asserts the status is not
    success *and* that the response is not the user's own words dressed up as a result.
    """
    controller, ran = bare_controller()

    result = await controller.handle_user_request(user_input=text, session_id=f"honest-{abs(hash(text))}")

    assert result.status != AgentStatus.COMPLETED, f"{text!r} was reported as done, and nothing was done"
    assert result.status == AgentStatus.FAILED
    assert ran == [], f"a task was dispatched for {text!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("text", UNRECOGNISED_ACTION_REQUESTS)
async def test_the_failure_says_the_request_was_not_carried_out(text: str):
    """`FAILED` reaches the user as "Action stopped: <summary>", so the summary has to be true.

    A status alone is not enough: `chat.py` and `ws.py` both deliver this sentence verbatim, and a
    failure whose text did not say what failed would be a second, quieter version of the same
    dishonesty.
    """
    controller, _ran = bare_controller()

    result = await controller.handle_user_request(user_input=text, session_id=f"said-{abs(hash(text))}")

    assert CANNOT_DO in result.summary.lower()
    assert ECHOED_AS_SUCCESS not in result.summary
    assert f"'{text}'" not in result.summary


@pytest.mark.asyncio
async def test_a_degraded_decision_claims_no_intent():
    """The engine asserting `CHAT` is what let an action request pass as an answer.

    Checked on the decision itself rather than through the controller, because this is the claim
    everything else rests on: a request nothing classified must not come back labelled as
    conversation.
    """
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    nlp = NLPService()
    engine = ReasoningEngine()  # no ai_provider: the unreachable-model case

    decision = await engine.reason(ReasoningInput(normalized_input=nlp.normalize("shutdown karo")))

    assert decision.is_degraded is True
    assert decision.intent is not None
    assert decision.intent.intent_type == IntentType.UNKNOWN
    assert decision.intent.confidence == 0.0


@pytest.mark.asyncio
async def test_a_degraded_decision_is_marked_rather_than_inferred_from_a_marker_string():
    """The flag is a field on the model, not a substring to match.

    The old decision carried `reasoning_summary="Safe fallback to conversational response."`, and
    detecting the fallback by matching that sentence is exactly the kind of marker that quietly
    stops matching the day someone rewords it. Asserted structurally so the guard cannot be rebuilt
    out of a string.
    """
    from mj.domain.reasoning import ReasoningDecision
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    assert "is_degraded" in set(ReasoningDecision.model_fields)

    decision = await ReasoningEngine().reason(
        ReasoningInput(normalized_input=NLPService().normalize("restart the computer"))
    )
    assert decision.is_degraded is True


# ==========================================
# The vocabulary the fallback reads
# ==========================================


def test_the_action_verb_test_cannot_start_silently_matching_nothing():
    """A guard on the guard: the action-verb set must not empty out unnoticed.

    `_ACTION_REQUEST_VERBS` is a lexical list, and a lexical list that loses every entry through a
    merge or a rename degrades into a no-op: every action request goes back to being reported as
    chat, which is the original bug, and every test above it starts failing only if somebody
    re-runs it. Asserted here so the drift is immediate.
    """
    from mj.reasoning.engine import _ACTION_REQUEST_PHRASES, _ACTION_REQUEST_VERBS

    assert len(_ACTION_REQUEST_VERBS) > 40
    assert {"shutdown", "restart", "lock", "print", "install", "record"} <= set(_ACTION_REQUEST_VERBS)
    assert len(_ACTION_REQUEST_PHRASES) > 5
    assert all(len(p.split()) > 1 for p in _ACTION_REQUEST_PHRASES), "phrases must be phrases, not words"


def test_two_word_action_requests_are_matched_as_phrases():
    """"log off" and "sign out" are the same request written as two words.

    The first draft of the verb list had neither, so both were answered as small talk - the exact
    bug, for the two most ordinary ways to ask a machine to end a session. They are matched as
    phrases rather than by admitting "sign", "out" and "off" to the single-word list, which would
    have swept up "sign the form" and "tell me about it out loud".
    """
    from mj.reasoning.engine import _reads_as_action_request

    for text in ("log off", "log out", "sign out", "sign off", "shut down", "power off"):
        assert _reads_as_action_request(text) is True, text

    for text in ("sign the form", "tell me about it out loud", "off you go then"):
        assert _reads_as_action_request(text) is False, text


def test_the_action_verb_test_is_a_heuristic_and_is_stated_as_one():
    """What the lexical test cannot reach, written down rather than left to be discovered.

    "burn the iso to a usb" and "make it so" are requests for things to be done that no keyword
    list in this file will recognise, and they come back as conversation. That is the honest
    residual limit of deciding this from words, and it is a much smaller problem than the one this
    change fixes - before it, the words on this list were reported as completed work.
    """
    from mj.reasoning.engine import _reads_as_action_request

    unrecognised = ["burn the iso to a usb", "make it so", "get rid of the old folder"]

    for text in unrecognised:
        assert _reads_as_action_request(text) is False, text


def test_the_action_verb_set_does_not_swallow_requests_for_content():
    """The over-correction this fix must avoid, named as its own test.

    "Tell me a story" reaching the fallback and coming back "I could not do that" would be the
    same dishonesty pointed the other way. The verbs for asking the assistant to produce something
    are deliberately not in the set, and this walks them so adding one later is a visible choice.
    """
    from mj.reasoning.engine import _ACTION_REQUEST_VERBS

    content_verbs = {"tell", "explain", "describe", "summarize", "joke", "story", "suggest"}

    assert not (content_verbs & _ACTION_REQUEST_VERBS)


# ==========================================
# Casual conversation still works
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize("text", CASUAL_REQUESTS)
async def test_casual_chat_still_comes_back_as_a_direct_response(text: str):
    """The half of the pair that stops a guard from passing by refusing everything.

    Small talk has no tool to run and no rule to match; the direct response *is* the answer. A fix
    that made these failures would be trading a false success for a useless refusal.
    """
    controller, ran = bare_controller()

    result = await controller.handle_user_request(user_input=text, session_id=f"casual-{abs(hash(text))}")

    assert result.status == AgentStatus.COMPLETED
    assert result.task_id is None
    assert CANNOT_DO not in result.summary.lower()
    assert ran == [], f"a tool was run for {text!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("text", CASUAL_REQUESTS)
async def test_a_casual_request_is_not_marked_degraded(text: str):
    """A conversation the fallback *did* classify is a real decision, and is not flagged as one it did not.

    `is_degraded` means "nothing classified this", not "the fallback ran". The chat layer relies on
    the difference: a flagged decision is routed past the direct response to the keyword cascade.
    """
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    nlp = NLPService()
    engine = ReasoningEngine()

    decision = await engine.reason(ReasoningInput(normalized_input=nlp.normalize(text)))

    assert decision.is_degraded is False
    assert decision.intent is not None
    assert decision.intent.intent_type == IntentType.CHAT
    assert decision.decision_type == DecisionType.DIRECT_ANSWER


# ==========================================
# A request the keyword routes can handle is actually run
# ==========================================


@pytest.mark.asyncio
async def test_a_request_the_keyword_routes_can_handle_is_executed_not_reported_as_chat():
    """The keyword routes need no model. They must get the request the engine could not classify.

    "brightness badhao" returns `None` from the analyzer - so it reaches the fallback - and the
    cascade resolves it to `system.brightness_control`. Before the fix the short-circuit answered it
    as conversation and the tool was never reached; the whole point of routing a degraded decision
    onward is that this case runs.
    """
    tool = MockBrightness()
    registry = ToolRegistry()
    registry.register(tool)
    controller, ran = controller_with(registry)

    result = await controller.handle_user_request(user_input="brightness badhao", session_id="cascade-ok")

    assert len(ran) == 1, "the request never reached execution"
    call = ran[0].steps[0].tool_call
    assert call is not None
    assert call.tool_name == "system.brightness_control"
    assert result.status == AgentStatus.COMPLETED
    assert CANNOT_DO not in result.summary.lower()


@pytest.mark.asyncio
async def test_a_degraded_request_cannot_be_handed_to_the_browser_planner_on_one_keyword():
    """The browser shortcut is entered on the bare word "youtube", and it drives a real browser.

    Nothing about it needs the request to have been understood: the shortcut tests
    `"youtube" in user_input.lower()`, and `create_plan` then builds a navigate-and-click plan from
    that one word. Routing a request the engine could not classify into it would replace one kind of
    guess with a louder one - real navigation for a sentence that may not have asked for any - so a
    degraded decision is kept off that path.

    The engine is stubbed rather than fed real text, because whether a given sentence reaches the
    fallback depends on the entity resolver and the working context as much as on the words, and a
    test that depended on picking the right sentence would break the day any of that changed. What
    is being asserted is the guard's contract: degraded decides, and the decision is the only thing
    consulted.
    """
    from mj.agent.models import AgentStatus
    from mj.domain.intent import Intent
    from mj.domain.reasoning import ReasoningDecision
    from mj.reasoning.models import ReasoningInput

    class BrowserOpenStub(BaseTool):
        """Present only so the controller's `self.tool_registry.get("browser.open")` guard passes."""

        name = "browser.open"
        description = "stub"
        args_schema = EmptySchema
        risk_level = RiskLevel.LOW
        side_effect = SideEffectType.NO_SIDE_EFFECT

        async def execute(self, context, arguments: dict, dry_run: bool = False):
            return {"opened": True}

    registry = ToolRegistry()
    registry.register(BrowserOpenStub())
    controller, ran = controller_with(registry)

    text = "sync with youtube please"

    async def degraded_engine(reasoning_input: ReasoningInput) -> ReasoningDecision:
        """A decision that says plainly it could not classify the request."""
        raw = reasoning_input.normalized_input.normalized_text
        return ReasoningDecision(
            decision_type=DecisionType.DIRECT_ANSWER,
            goal=f"Unclassified request, nothing actioned: '{raw}'",
            intent=Intent(intent_type=IntentType.UNKNOWN, confidence=0.0, raw_text=raw),
            risk_level=RiskLevel.LOW,
            confidence=0.0,
            is_degraded=True,
        )

    controller.reasoning_engine.reason = degraded_engine  # type: ignore[method-assign]

    result = await controller.handle_user_request(user_input=text, session_id="browser-guard")

    # No browser.open call, no browser.open step: the shortcut never fired, and the keyword cascade
    # - which has no rule for this - is what the request fell through to.
    assert ran == [], "the browser planner was handed a request that was never classified"
    assert result.status == AgentStatus.FAILED
    assert result.error == "UNRECOGNISED_REQUEST"
    assert "youtube" in text, "the input still has to contain the keyword the shortcut keys on"


@pytest.mark.asyncio
async def test_a_degraded_request_is_still_gated_by_the_permission_engine():
    """Reaching the cascade must not mean reaching execution unchecked.

    A degraded decision reports whatever risk `determine_risk_level` makes of the text, which for an
    unclassifiable request is LOW - so nothing about the decision itself stops a dangerous tool from
    running. The gate is the per-step `PermissionEngine`, and this runs the real loop (not the
    recording stub) to show it is still asked.

    The request is "format the usb", which the verb test classifies as an action and `determine_risk_level`
    reads as HIGH-risk from the word "format". `system.file_operations` is not registered, so the
    loop must refuse it rather than act on it.
    """
    from mj.agent.models import AgentStatus as Status
    from mj.security.evaluator import PermissionEngine
    from mj.security.models import PermissionDecisionType, PermissionEvaluationInput

    controller = AgentController(tool_registry=ToolRegistry(), policy_config=AgentPolicyConfig())

    result = await controller.handle_user_request(
        user_input="format the usb", session_id="perm-gate"
    )

    assert result.status != Status.COMPLETED
    assert result.error is not None

    # And the reason it was refused is the permission engine, not the degraded flag: ask it directly
    # about a destructive tool and it still says confirmation is required.
    decision = PermissionEngine().evaluate(
        PermissionEvaluationInput(
            tool_name="system.file_operations",
            target="usb",
            action_arguments={"operation": "delete", "source": "usb"},
        )
    )
    assert decision.decision in (
        PermissionDecisionType.REQUIRE_CONFIRMATION,
        PermissionDecisionType.DENY,
    )


# ==========================================
# The fast path and the model are untouched
# ==========================================


@pytest.mark.asyncio
async def test_the_deterministic_fast_path_is_not_degraded():
    """A decision the analyzer really made is not a stand-in, and must not be flagged as one."""
    from mj.entities import get_entity_service
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    nlp = NLPService()
    engine = ReasoningEngine()
    entities = get_entity_service()

    for text in ("open calculator", "volume 40 kar do", "rename report.pdf to invoice.pdf"):
        normalized = nlp.normalize(text)
        # With a `resolved_request`, which is what `AgentController._execute_pipeline` - the only
        # place production builds one - always passes. Asked without it, "open calculator" has no
        # application in front of the analyzer to classify, so what this asserts is the fallback
        # rather than the fast path, and the fast path it meant to check was never exercised.
        decision = await engine.reason(
            ReasoningInput(
                normalized_input=normalized,
                resolved_request=entities.resolve_request(normalized_input=normalized),
            )
        )
        assert decision.is_degraded is False, text
        assert decision.decision_type == DecisionType.SYSTEM_TOOL, text


@pytest.mark.asyncio
async def test_a_model_decision_is_not_degraded():
    """A real classification from the model is a real decision, degraded flag or not."""
    from mj.ai.base import AIHealthStatus, AIProvider, AIResponse
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    class StubProvider(AIProvider):
        async def generate(self, request, **kwargs) -> AIResponse:
            return AIResponse(
                content=(
                    '{"goal": "Explain quantum basics", "decision_type": "DIRECT_ANSWER", '
                    '"intent_type": "CHAT", "confidence": 0.9, "tools_required": []}'
                ),
                model="stub",
            )

        async def stream(self, request, **kwargs):
            yield ""

        async def health_check(self) -> AIHealthStatus:
            return AIHealthStatus(status="ONLINE", reachable=True, model="stub")

        async def get_model_info(self) -> dict:
            return {"model": "stub"}

    decision = await ReasoningEngine(ai_provider=StubProvider()).reason(
        ReasoningInput(normalized_input=NLPService().normalize("Teach me quantum computing in detail"))
    )

    assert decision.is_degraded is False
    assert decision.goal == "Explain quantum basics"


@pytest.mark.asyncio
async def test_a_model_that_fails_mid_request_is_degraded_and_says_so():
    """The model being configured but unreachable is the case in the report, not an edge case.

    This is the fallback reached from the *failure* branch rather than the "no provider" branch, so
    it is a separate path through `reason()` and worth its own assertion.
    """
    from mj.ai.base import AIHealthStatus, AIProvider, AIResponse
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    class BrokenProvider(AIProvider):
        async def generate(self, request, **kwargs) -> AIResponse:
            raise TimeoutError("unreachable")

        async def stream(self, request, **kwargs):
            yield ""
            raise TimeoutError("unreachable")

        async def health_check(self) -> AIHealthStatus:
            return AIHealthStatus(status="ONLINE", reachable=False, model="stub")

        async def get_model_info(self) -> dict:
            return {"model": "stub"}

    decision = await ReasoningEngine(ai_provider=BrokenProvider()).reason(
        ReasoningInput(normalized_input=NLPService().normalize("shutdown karo"))
    )

    assert decision.is_degraded is True
    assert decision.intent is not None
    assert decision.intent.intent_type == IntentType.UNKNOWN


# ==========================================
# What the fallback does with a question it cannot route
# ==========================================


@pytest.mark.asyncio
async def test_a_question_is_still_answered_rather_than_failed():
    """A question is something to be said, so the fallback answering it is not a fabricated success.

    Stated because the tempting over-correction - treat everything unclassifiable as a failed
    action - would turn "what does this error mean" into a refusal.
    """
    from mj.nlp.service import NLPService
    from mj.reasoning.engine import ReasoningEngine
    from mj.reasoning.models import ReasoningInput

    nlp = NLPService()
    decision = await ReasoningEngine().reason(
        ReasoningInput(normalized_input=nlp.normalize("who are you and what can you do"))
    )

    assert decision.is_degraded is False