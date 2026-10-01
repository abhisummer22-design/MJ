"""ReasoningEngine coordinating perceptual analysis, deterministic paths, and AI reasoning."""

import json
import logging
import re
from typing import Any

from pydantic import ValidationError

from mj.ai.base import AIProvider, ChatMessagePayload
from mj.domain.enums import DecisionType, IntentType, RiskLevel
from mj.domain.intent import Intent
from mj.domain.reasoning import ReasoningDecision
from mj.reasoning.analyzer import DeterministicAnalyzer
from mj.reasoning.confidence import calculate_reasoning_confidence
from mj.reasoning.context import (
    build_compact_reasoning_context,
    get_reasoning_system_prompt,
)
from mj.reasoning.models import AIReasoningPayload, ReasoningInput
from mj.reasoning.policy import (
    determine_risk_level,
    get_default_failure_strategy,
    get_default_verification_strategy,
    is_confirmation_required,
)

logger = logging.getLogger("mj.reasoning")


_ACTION_REQUEST_VERBS: frozenset[str] = frozenset(
    {
        # Power and session state - the requests in the original bug report.
        "shutdown", "shut", "restart", "reboot", "logout", "signout",
        "hibernate", "suspend", "sleep", "standby",
        "lock", "unlock",
        # Device and network state.
        "enable", "disable", "toggle", "wifi", "bluetooth", "airplane",
        # Capture, output and hardware.
        "print", "scan", "screenshot", "record", "play", "pause", "next", "previous",
        "volume", "brightness", "mute", "unmute",
        # Files and storage.
        "backup", "restore", "empty", "sort", "compress", "unzip", "zip", "format",
        "sync", "convert", "download", "upload", "export",
        # Install and scheduling.
        "install", "uninstall", "schedule", "remind", "alarm", "timer",
        # Communication and organisation.
        "translate", "call", "email", "message", "contact",
    }
)
"""Verbs that ask for something to be done to the machine, for the fallback to notice.

The fallback runs only when the analyzer, and then the model, both declined to classify the
request. Everything still depends on one question there: is this something to be *done* or something
to be *said*? `mj.nlp.classifier`'s `is_command` answers part of it and misses most of these -
"restart the computer", "lock the screen" and "print the document" all reach the fallback as
ambiguous - while its `is_conversational` false-fires on its own vocabulary ("sleep the machine",
which contains "machine"). So the verb test is stated here, where it can be read and tested, rather
than inferred from a flag that is right about neither.

Deliberately absent: "tell", "explain" and "show". "Tell me a story" and "tell me a joke" are
requests for content, not for an action on the machine, and treating them as actions would trade a
false success for a refusal the user cannot understand. The set is walked against both lists in
`mj/tests/unit/test_degraded_fallback_reporting.py` - by `test_the_action_verb_test_cannot_start_
silently_matching_nothing`, `test_two_word_action_requests_are_matched_as_phrases` and
`test_the_action_verb_set_does_not_swallow_requests_for_content` - so a verb added here without a
matching case shows up as a failure rather than as drift.
"""


_ACTION_REQUEST_PHRASES: tuple[str, ...] = (
    "log off", "log out", "sign out", "sign off", "shut down", "power off", "power on",
    "check disk", "disk space", "empty recycle", "take screenshot", "screen shot",
)
"""Action requests that are two words, and so cannot be a set of single words.

Matched as phrases because splitting them into their parts costs more than it buys: "sign" and
"out" on their own are ordinary words, and admitting them to the verb list above would make
"sign the form" and "tell me about it out loud" look like requests to end a session.
"""


def _reads_as_action_request(text: str) -> bool:
    """Whether the request asks for something to be done, by the only evidence there is: its verbs."""
    lowered = text.lower()
    words = re.findall(r"[a-zA-Z]+", lowered)
    if any(word in _ACTION_REQUEST_VERBS for word in words):
        return True
    return any(phrase in lowered for phrase in _ACTION_REQUEST_PHRASES)


class ReasoningEngine:
    """Core reasoning engine producing structured tactical decisions for future action."""

    def __init__(
        self,
        ai_provider: AIProvider | None = None,
        analyzer: DeterministicAnalyzer | None = None,
    ) -> None:
        self.ai_provider = ai_provider
        self.analyzer = analyzer or DeterministicAnalyzer()

    async def reason(self, reasoning_input: ReasoningInput) -> ReasoningDecision:
        """Evaluate input to synthesize a strictly-typed ReasoningDecision."""
        # 1. Deterministic Fast-Path & Ambiguity / Safety Evaluation
        fast_decision = self.analyzer.analyze(reasoning_input)
        if fast_decision is not None:
            return fast_decision

        # 2. AI-Assisted Structured Reasoning (if AI provider configured)
        if self.ai_provider is not None:
            try:
                ai_decision = await self._reason_with_ai(reasoning_input)
                if ai_decision is not None:
                    return ai_decision
            except Exception as e:  # noqa: BLE001
                logger.warning(f"AI reasoning call failed safely: {e}. Falling back to safe policy.")

        # 3. Conservative Fallback Decision
        return self._create_fallback_decision(reasoning_input)

    async def _reason_with_ai(self, reasoning_input: ReasoningInput) -> ReasoningDecision | None:
        """Call AI provider and validate structured JSON response."""
        context_payload = build_compact_reasoning_context(reasoning_input)
        system_prompt = get_reasoning_system_prompt()

        user_content = json.dumps(context_payload, ensure_ascii=False)
        messages = [
            ChatMessagePayload(role="system", content=system_prompt),
            ChatMessagePayload(role="user", content=user_content),
        ]

        if not self.ai_provider:
            return None

        response = await self.ai_provider.generate(
            request=messages,  # type: ignore[arg-type]
            temperature=0.1,  # Low temperature for deterministic structured reasoning
        )

        content = response.content.strip()

        # Clean potential markdown fences ```json ... ```
        if "```" in content:
            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
            if match:
                content = match.group(1)
            else:
                content = re.sub(r"```(?:json)?|```", "", content).strip()

        # Parse JSON
        try:
            parsed_dict = json.loads(content)
        except json.JSONDecodeError as err:
            logger.warning(f"AI returned invalid JSON: {err} | Raw: {content[:200]}")
            return None

        # Validate with Pydantic
        try:
            payload = AIReasoningPayload.model_validate(parsed_dict)
        except ValidationError as val_err:
            logger.warning(f"AI output failed Pydantic validation: {val_err}")
            return None

        # Synthesize verified domain ReasoningDecision
        text = reasoning_input.normalized_input.normalized_text
        risk = determine_risk_level(payload.decision_type, text)
        conf_req = is_confirmation_required(risk, payload.decision_type) or payload.confirmation_required

        classified_intent = Intent(
            intent_type=payload.intent_type,
            confidence=payload.confidence,
            entities={
                e["type"]: e["value"]
                for e in context_payload.get("entities", [])
                if isinstance(e, dict) and "type" in e
            },
            raw_text=text,
        )

        verif_strat = payload.verification_strategy or get_default_verification_strategy(
            payload.decision_type,
            payload.intent_type,
        )

        final_confidence = calculate_reasoning_confidence(
            decision_type=payload.decision_type,
            reasoning_input=reasoning_input,
            base_confidence=payload.confidence,
        )

        return ReasoningDecision(
            decision_type=payload.decision_type,
            goal=payload.goal,
            intent=classified_intent,
            entities={
                e["type"]: e["value"]
                for e in context_payload.get("entities", [])
                if isinstance(e, dict) and "type" in e
            },
            context_required=bool(context_payload.get("active_application") or context_payload.get("active_website")),
            memory_required=bool(context_payload.get("relevant_memories")),
            tools_required=payload.tools_required,
            plan_required=payload.plan_required,
            risk_level=risk,
            confirmation_required=conf_req,
            verification_strategy=verif_strat,
            failure_strategy=payload.failure_strategy.value,
            confidence=final_confidence,
            reasoning_summary=payload.reasoning_summary or "AI-assisted reasoning decision",
        )

    def _create_fallback_decision(self, reasoning_input: ReasoningInput) -> ReasoningDecision:
        """Decide for an input that neither the fast path nor the model could classify.

        Both outcomes below used to be one: a fabricated `CHAT` intent and a goal that echoed the
        user's own words back at them, which the controller then reported as a completed answer.
        An action request that reached here ("shutdown karo") therefore came back looking exactly
        like a greeting that reached here, and the user was told their request had been handled when
        nothing had been done at all - worse than an error, because an error is noticed.

        So this asks a real question of the text instead of assuming the answer - whether the
        request asks for something to be done or something to be said (`_reads_as_conversation`):

        * Said - a greeting, a question, small talk. Nothing needs doing, so `DIRECT_ANSWER` is a
          true statement about the request rather than a substitute for one, and the chat layer
          answers it.
        * An action request - anything whose verbs ask for the machine to be changed. No intent is
          claimed for it (`IntentType.UNKNOWN`, which is what is actually known) and the decision is
          marked `is_degraded`, so that nothing downstream reports it as an answer:
          `AgentController` hands the request to the keyword routes first, and says plainly that it
          could not do it if none of them can.

        Note what is *not* in the second case: an input that is neither recognisably an action nor
        recognisably conversation stays conversation. Treating "cannot be placed" as "must be an
        action" is the same error wearing a different hat - it refuses "tell me a story", which is
        not what anything here is trying to stop.
        """
        text = reasoning_input.normalized_input.normalized_text

        if self._reads_as_conversation(reasoning_input.normalized_input):
            return ReasoningDecision(
                decision_type=DecisionType.DIRECT_ANSWER,
                goal=f"Respond to user query: '{text}'",
                intent=Intent(
                    intent_type=IntentType.CHAT,
                    confidence=0.50,
                    entities={},
                    raw_text=text,
                ),
                entities={},
                context_required=False,
                memory_required=False,
                tools_required=[],
                plan_required=False,
                risk_level=RiskLevel.LOW,
                confirmation_required=False,
                verification_strategy=get_default_verification_strategy(DecisionType.DIRECT_ANSWER, IntentType.CHAT),
                failure_strategy=get_default_failure_strategy(DecisionType.DIRECT_ANSWER).value,
                confidence=0.50,
                reasoning_summary="Fallback classified the input as conversation, so there is nothing to do.",
                is_degraded=False,
            )

        # Not classifiable, so nothing is claimed about it. The goal says what happened rather
        # than parroting the request, because this string is the last thing standing between the
        # user and a "here is what you asked for" reply that looks like work that was done.
        risk = determine_risk_level(DecisionType.DIRECT_ANSWER, text)

        return ReasoningDecision(
            decision_type=DecisionType.DIRECT_ANSWER,
            goal=f"Unclassified request, nothing actioned: '{text}'",
            intent=Intent(
                intent_type=IntentType.UNKNOWN,
                confidence=0.0,
                entities={},
                raw_text=text,
            ),
            entities={},
            context_required=False,
            memory_required=False,
            tools_required=[],
            plan_required=False,
            risk_level=risk,
            confirmation_required=is_confirmation_required(risk, DecisionType.DIRECT_ANSWER),
            verification_strategy=get_default_verification_strategy(DecisionType.DIRECT_ANSWER, IntentType.UNKNOWN),
            failure_strategy=get_default_failure_strategy(DecisionType.DIRECT_ANSWER).value,
            confidence=0.0,
            reasoning_summary="Fallback: nothing classified this request, so it is not treated as an answer.",
            is_degraded=True,
        )

    @staticmethod
    def _reads_as_conversation(normalized_input: Any) -> bool:
        """Whether the input asks for something to be said rather than something to be done.

        Only a positive signal makes something an action request; everything else is conversation.
        The direction of the default is the whole decision. An input the analyzer and the model both
        passed over is far more often something to be said - "Tell me a story", "tell me a joke" -
        than something to be done, and an earlier draft of this that treated "cannot be placed" as
        "must be an action" refused them, which is the same dishonesty pointed the other way. The
        request that genuinely cannot be handled is still reported honestly: it reaches the keyword
        routes, finds no tool, and `AgentController` says so.

        An action signal wins over a conversational or question-shaped reading of the same words.
        "Can you shut it down?" is a question that asks for something to be done, and the shared
        classifier marks "hibernate karo" conversational on the strength of the "hi" inside
        "hibernate" - neither may be answered as a greeting.
        """
        return not (
            normalized_input.is_command
            or _reads_as_action_request(normalized_input.normalized_text)
        )
