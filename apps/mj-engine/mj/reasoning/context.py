"""Context preparation and compact payload formatting for reasoning."""

from typing import Any

from mj.reasoning.models import ReasoningInput


def build_compact_reasoning_context(reasoning_input: ReasoningInput) -> dict[str, Any]:
    """Extract and format essential context dimensions into a compact, safe payload."""
    inp = reasoning_input.normalized_input
    wc = reasoning_input.working_context
    req = reasoning_input.resolved_request

    context_payload: dict[str, Any] = {
        "user_input": inp.normalized_text,
        "language": inp.language.value,
        "utterance_category": inp.utterance_category.value,
    }

    # Working Context Dimensions
    if wc:
        context_payload["active_application"] = wc.active_application
        context_payload["active_website"] = wc.active_website
        context_payload["active_location"] = wc.active_location
        context_payload["active_search_query"] = wc.active_search_query
        context_payload["current_topic"] = wc.current_topic

    # Resolved Entities
    if req and req.entities:
        context_payload["entities"] = [
            {
                "type": e.entity_type.value,
                "value": e.normalized_value or e.value,
            }
            for e in req.entities
        ]
    else:
        context_payload["entities"] = []

    # Resolved References
    if req and req.resolved_entities:
        context_payload["resolved_references"] = [
            {
                "source": e.source_text,
                "target": e.normalized_value,
                "type": e.entity_type.value,
            }
            for e in req.resolved_entities
        ]
    else:
        context_payload["resolved_references"] = []

    # Ambiguities
    if req and req.ambiguous_items:
        context_payload["ambiguities"] = req.ambiguous_items
    elif wc and wc.ambiguous_references:
        context_payload["ambiguities"] = wc.ambiguous_references
    else:
        context_payload["ambiguities"] = []

    # Relevant Long-Term Memories
    if reasoning_input.relevant_memories:
        context_payload["relevant_memories"] = [
            {
                "category": m.get("category"),
                "content": m.get("content"),
                "importance": m.get("importance"),
            }
            for m in reasoning_input.relevant_memories
        ]
    else:
        context_payload["relevant_memories"] = []

    return context_payload


def get_reasoning_system_prompt() -> str:
    """Return strict operational system prompt for AI structured reasoning."""
    return (
        "You are the MJ AI Reasoning Engine. Analyze the user prompt and context to determine tactical decisions.\n"
        "Rules:\n"
        "1. Never execute tools or commands directly.\n"
        "2. Do not include chain-of-thought, internal monologue, or private thoughts.\n"
        "3. Output strictly valid JSON conforming to the schema:\n"
        "{\n"
        '  "goal": "<clear user objective>",\n'
        '  "decision_type": "DIRECT_ANSWER | MEMORY_LOOKUP | WEB_SEARCH | SYSTEM_TOOL | BROWSER_TOOL | GMAIL_TOOL | MULTI_STEP_TASK | ASK_CLARIFICATION | REFUSE_UNSAFE_ACTION",\n'
        '  "intent_type": "CHAT | SYSTEM_ACTION | FILE_ACTION | BROWSER_ACTION | WEB_SEARCH | GMAIL_ACTION | MEMORY_QUERY | MULTI_STEP_TASK | UNKNOWN",\n'
        '  "complexity": "SIMPLE | COMPLEX",\n'
        '  "plan_required": true/false,\n'
        '  "tools_required": ["<tool_name>"],\n'
        '  "risk_level": "LOW | MEDIUM | HIGH",\n'
        '  "confirmation_required": true/false,\n'
        '  "verification_strategy": "<strategy>",\n'
        '  "failure_strategy": "RETRY | ALTERNATIVE | ASK_USER | FAIL | CANCEL",\n'
        '  "confidence": 0.0-1.0,\n'
        '  "reasoning_summary": "<concise rationale>"\n'
        "}\n"
        "4. If multiple candidates exist or input is ambiguous, set decision_type to ASK_CLARIFICATION.\n"
        "5. If harmful, set decision_type to REFUSE_UNSAFE_ACTION.\n"
        "6. For DIRECT_ANSWER only, 'goal' is the literal reply shown to the user verbatim - not an "
        "internal note. No tool runs for DIRECT_ANSWER, so it must never claim an action is happening, "
        "was started, or is done (e.g. never write 'Opening YouTube' or 'I am doing X now'). If the "
        "request needs a real action, choose SYSTEM_TOOL/BROWSER_TOOL/etc. instead of DIRECT_ANSWER, "
        "even when the wording is misspelled or informally phrased - do not let typos push an "
        "actionable request into DIRECT_ANSWER.\n"
    )
