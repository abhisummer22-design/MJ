"""Core DecisionRouter producing validated RouteDecision plans for downstream execution."""

from mj.decision.models import RouteDecision, RoutePriority, RouteType, TargetCapability
from mj.decision.policies import (
    determine_route_priority,
    map_decision_to_route_type,
    resolve_system_target_capability,
)
from mj.decision.validator import DecisionValidator
from mj.domain.enums import DecisionType, RiskLevel
from mj.domain.reasoning import ReasoningDecision
from mj.reasoning.models import ReasoningInput


class DecisionRouter:
    """Consumes reasoning decisions and perceptual state to produce tactical route decisions."""

    def __init__(self, validator: DecisionValidator | None = None) -> None:
        self.validator = validator or DecisionValidator()

    def route(
        self,
        reasoning_decision: ReasoningDecision,
        reasoning_input: ReasoningInput,
    ) -> RouteDecision:
        """Evaluate reasoning decision against perceptual state and produce a validated RouteDecision."""
        text = reasoning_input.normalized_input.normalized_text
        lower = text.lower().strip()
        wc = reasoning_input.working_context
        req = reasoning_input.resolved_request

        # 1. Precedence 1: Unsafe / Destructive Request
        if reasoning_decision.decision_type == DecisionType.REFUSE_UNSAFE_ACTION:
            route = RouteDecision(
                route_type=RouteType.SAFE_REFUSAL,
                source_decision=DecisionType.REFUSE_UNSAFE_ACTION,
                target_capability=TargetCapability.SAFETY_GUARD,
                goal=reasoning_decision.goal,
                requires_task=False,
                requires_confirmation=False,
                risk_level=RiskLevel.HIGH,
                priority=RoutePriority.CRITICAL,
                confidence=1.0,
                reason="Refused explicitly unsafe or destructive request.",
                extracted_entities=reasoning_decision.entities,
            )
            return self.validator.validate_and_normalize(route)

        # 2. Precedence 2: Ambiguity / Clarification Requirement
        if (
            reasoning_decision.decision_type == DecisionType.ASK_CLARIFICATION
            or (req and req.ambiguous_items)
            or (wc and wc.ambiguous_references)
        ):
            ambig_cands = []
            if req and req.ambiguous_items:
                ambig_cands = req.ambiguous_items
            elif wc and wc.ambiguous_references:
                ambig_cands = wc.ambiguous_references

            route = RouteDecision(
                route_type=RouteType.CLARIFICATION,
                source_decision=reasoning_decision.decision_type,
                target_capability=TargetCapability.CLARIFICATION_HANDLER,
                goal=reasoning_decision.goal,
                requires_task=False,
                requires_confirmation=False,
                requires_clarification=True,
                risk_level=RiskLevel.LOW,
                priority=RoutePriority.NORMAL,
                confidence=0.50,
                reason="Multiple candidate targets or ambiguous reference requires user clarification.",
                extracted_entities=reasoning_decision.entities,
                metadata={"ambiguous_candidates": ambig_cands},
            )
            return self.validator.validate_and_normalize(route)

        # 3. Precedence 3: Missing Required Entity / Parameter Verification
        if (
            reasoning_decision.decision_type == DecisionType.SYSTEM_TOOL
            and "volume" in lower
            and "set" in lower
            and not any(c.isdigit() for c in lower)
            and not any(w in lower for w in ("mute", "unmute", "kam", "zyada"))
        ):
            route = RouteDecision(
                route_type=RouteType.CLARIFICATION,
                source_decision=reasoning_decision.decision_type,
                target_capability=TargetCapability.CLARIFICATION_HANDLER,
                goal=reasoning_decision.goal,
                requires_clarification=True,
                risk_level=RiskLevel.LOW,
                confidence=0.50,
                reason="Missing required volume level percentage or target value.",
                extracted_entities=reasoning_decision.entities,
            )
            return self.validator.validate_and_normalize(route)

        if reasoning_decision.decision_type == DecisionType.BROWSER_TOOL:
            # Check if reference is missing both entity target and contextual target
            has_website = bool(reasoning_decision.entities.get("website")) or bool(wc and wc.active_website)
            has_app = bool(reasoning_decision.entities.get("application")) or bool(wc and wc.active_application)
            has_query = bool(reasoning_decision.entities.get("search_query"))
            if not has_website and not has_app and not has_query:
                route = RouteDecision(
                    route_type=RouteType.CLARIFICATION,
                    source_decision=reasoning_decision.decision_type,
                    target_capability=TargetCapability.CLARIFICATION_HANDLER,
                    goal=reasoning_decision.goal,
                    requires_clarification=True,
                    confidence=0.50,
                    reason="Browser operation lacks target website or active browser context.",
                    extracted_entities=reasoning_decision.entities,
                )
                return self.validator.validate_and_normalize(route)

        # 4. Precedence 4: Long-Term Memory Lookup State
        if reasoning_decision.decision_type == DecisionType.MEMORY_LOOKUP:
            memories = reasoning_input.relevant_memories
            has_memory = bool(memories)
            route = RouteDecision(
                route_type=RouteType.MEMORY_RESPONSE,
                source_decision=DecisionType.MEMORY_LOOKUP,
                target_capability=TargetCapability.MEMORY,
                goal=reasoning_decision.goal,
                requires_memory=True,
                requires_task=False,
                risk_level=RiskLevel.LOW,
                priority=RoutePriority.NORMAL,
                confidence=reasoning_decision.confidence,
                reason="Retrieved relevant long-term memory." if has_memory else "No matching memory found in store.",
                extracted_entities=reasoning_decision.entities,
                metadata={"memory_found": has_memory, "memories": memories},
            )
            return self.validator.validate_and_normalize(route)

        # 5. Precedence 5: Standard Tactical Decision Mapping
        route_type, capability = map_decision_to_route_type(reasoning_decision.decision_type)

        # Specialize system capability
        if route_type == RouteType.SYSTEM_ACTION:
            capability = resolve_system_target_capability(text, reasoning_decision.entities)

        priority = determine_route_priority(reasoning_decision)
        req_task = reasoning_decision.plan_required or (route_type == RouteType.TASK)
        req_web = route_type == RouteType.WEB_SEARCH
        req_conf = reasoning_decision.confirmation_required or (reasoning_decision.risk_level == RiskLevel.HIGH)

        route = RouteDecision(
            route_type=route_type,
            source_decision=reasoning_decision.decision_type,
            target_capability=capability,
            goal=reasoning_decision.goal,
            requires_task=req_task,
            requires_confirmation=req_conf,
            requires_memory=reasoning_decision.memory_required,
            requires_web=req_web,
            requires_clarification=False,
            risk_level=reasoning_decision.risk_level,
            priority=priority,
            confidence=reasoning_decision.confidence,
            reason=f"Routed {reasoning_decision.decision_type.value} to {route_type.value} ({capability.value}).",
            extracted_entities=reasoning_decision.entities,
            metadata={
                "verification_strategy": reasoning_decision.verification_strategy,
                "failure_strategy": reasoning_decision.failure_strategy,
                "reasoning_summary": reasoning_decision.reasoning_summary,
            },
        )

        return self.validator.validate_and_normalize(route)
