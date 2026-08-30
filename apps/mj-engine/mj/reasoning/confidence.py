"""Confidence calibration policies for reasoning decisions."""

from mj.domain.enums import DecisionType
from mj.reasoning.models import ReasoningInput


def calculate_reasoning_confidence(
    decision_type: DecisionType,
    reasoning_input: ReasoningInput,
    base_confidence: float = 0.95,
) -> float:
    """Compute bounded confidence score [0.0 - 1.0] for a reasoning decision."""
    wc = reasoning_input.working_context
    req = reasoning_input.resolved_request

    # Ambiguous situations cap confidence at 0.50
    if decision_type == DecisionType.ASK_CLARIFICATION:
        return min(0.50, base_confidence)

    if req and req.ambiguous_items:
        return 0.50

    if wc and wc.ambiguous_references:
        return 0.50

    # High clarity deterministic paths
    if base_confidence >= 0.90:
        return round(min(1.0, base_confidence), 2)

    return round(max(0.0, min(1.0, base_confidence)), 2)
