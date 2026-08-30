"""Goal synthesis and strategic capability mapping for reasoning."""

from mj.domain.enums import DecisionType, IntentType
from mj.domain.intent import Intent
from mj.domain.reasoning import ReasoningDecision
from mj.reasoning.models import ReasoningInput
from mj.reasoning.policy import (
    determine_risk_level,
    get_default_failure_strategy,
    get_default_verification_strategy,
    is_confirmation_required,
)


def synthesize_user_goal(text: str, decision_type: DecisionType, entities: dict[str, str]) -> str:
    """Synthesize a clear, concise operational goal from user text and extracted entities."""
    clean = text.strip()

    if decision_type == DecisionType.MEMORY_LOOKUP:
        return f"Retrieve memory regarding: {clean}"

    if decision_type == DecisionType.WEB_SEARCH:
        query = entities.get("search_query") or clean
        return f"Search the web for '{query}'"

    if decision_type == DecisionType.GMAIL_TOOL:
        recipient = entities.get("person") or entities.get("email") or "recipient"
        return f"Compose and send email to {recipient}"

    if decision_type == DecisionType.BROWSER_TOOL:
        site = entities.get("website") or "browser"
        query = entities.get("search_query")
        if query:
            return f"Search '{query}' on {site}"
        return f"Open {site}"

    if decision_type == DecisionType.SYSTEM_TOOL:
        app = entities.get("application")
        folder = entities.get("folder") or entities.get("location")
        if folder and "banao" in clean.lower():
            return f"Create folder '{entities.get('object', folder)}' in {folder}"
        if app:
            return f"Open application '{app}'"
        return f"Execute system action for '{clean}'"

    if decision_type == DecisionType.DIRECT_ANSWER:
        return f"Answer user question: '{clean}'"

    if decision_type == DecisionType.ASK_CLARIFICATION:
        return f"Request user clarification for ambiguous target in '{clean}'"

    if decision_type == DecisionType.REFUSE_UNSAFE_ACTION:
        return f"Refuse potentially destructive or unsafe request: '{clean}'"

    return f"Process user request: '{clean}'"


def build_deterministic_decision(
    decision_type: DecisionType,
    reasoning_input: ReasoningInput,
    tools_required: list[str] | None = None,
    plan_required: bool = False,
    confidence: float = 0.95,
    summary: str | None = None,
) -> ReasoningDecision:
    """Construct a complete, strictly-typed ReasoningDecision object."""
    text = reasoning_input.normalized_input.normalized_text
    req = reasoning_input.resolved_request
    wc = reasoning_input.working_context

    # Aggregate extracted entities
    entities_map: dict[str, str] = {}
    if req:
        for e in req.entities:
            entities_map[e.entity_type.value.lower()] = str(e.normalized_value or e.value)
        for e in req.resolved_entities:
            entities_map[e.entity_type.value.lower()] = str(e.normalized_value or e.value)

    if wc:
        if wc.active_application and "application" not in entities_map:
            entities_map["application"] = wc.active_application
        if wc.active_website and "website" not in entities_map:
            entities_map["website"] = wc.active_website
        if wc.active_location and "location" not in entities_map:
            entities_map["location"] = wc.active_location

    goal = synthesize_user_goal(text, decision_type, entities_map)
    risk = determine_risk_level(decision_type, text)
    conf_req = is_confirmation_required(risk, decision_type)

    intent_map = {
        DecisionType.DIRECT_ANSWER: IntentType.CHAT,
        DecisionType.MEMORY_LOOKUP: IntentType.MEMORY_QUERY,
        DecisionType.WEB_SEARCH: IntentType.WEB_SEARCH,
        DecisionType.SYSTEM_TOOL: IntentType.SYSTEM_ACTION,
        DecisionType.BROWSER_TOOL: IntentType.BROWSER_ACTION,
        DecisionType.GMAIL_TOOL: IntentType.GMAIL_ACTION,
        DecisionType.MULTI_STEP_TASK: IntentType.MULTI_STEP_TASK,
        DecisionType.ASK_CLARIFICATION: IntentType.UNKNOWN,
        DecisionType.REFUSE_UNSAFE_ACTION: IntentType.UNKNOWN,
    }

    classified_intent = Intent(
        intent_type=intent_map.get(decision_type, IntentType.UNKNOWN),
        confidence=confidence,
        entities=entities_map,
        raw_text=text,
    )

    verif_strategy = get_default_verification_strategy(decision_type, classified_intent.intent_type)
    fail_strategy = get_default_failure_strategy(
        decision_type,
        is_ambiguous=(decision_type == DecisionType.ASK_CLARIFICATION),
    )

    return ReasoningDecision(
        decision_type=decision_type,
        goal=goal,
        intent=classified_intent,
        entities=entities_map,
        context_required=(wc is not None and bool(wc.active_application or wc.active_website or wc.active_location)),
        memory_required=(decision_type == DecisionType.MEMORY_LOOKUP or bool(reasoning_input.relevant_memories)),
        tools_required=tools_required or [],
        plan_required=plan_required,
        risk_level=risk,
        confirmation_required=conf_req,
        verification_strategy=verif_strategy,
        failure_strategy=fail_strategy.value,
        confidence=confidence,
        reasoning_summary=summary or f"Deterministic classification for {decision_type.value}",
    )
