"""ReasoningEngine coordinating perceptual analysis, deterministic paths, and AI reasoning."""

import json
import logging
import re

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
        """Construct safe default decision when neither fast-path nor AI succeeds."""
        text = reasoning_input.normalized_input.normalized_text
        risk = RiskLevel.LOW
        conf_req = False

        classified_intent = Intent(
            intent_type=IntentType.CHAT,
            confidence=0.50,
            entities={},
            raw_text=text,
        )

        return ReasoningDecision(
            decision_type=DecisionType.DIRECT_ANSWER,
            goal=f"Respond to user query: '{text}'",
            intent=classified_intent,
            entities={},
            context_required=False,
            memory_required=False,
            tools_required=[],
            plan_required=False,
            risk_level=risk,
            confirmation_required=conf_req,
            verification_strategy=get_default_verification_strategy(DecisionType.DIRECT_ANSWER, IntentType.CHAT),
            failure_strategy=get_default_failure_strategy(DecisionType.DIRECT_ANSWER).value,
            confidence=0.50,
            reasoning_summary="Safe fallback to conversational response.",
        )
