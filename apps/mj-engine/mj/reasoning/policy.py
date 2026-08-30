"""Policy rules, risk evaluations, and safety constraints for the reasoning engine."""

import re
from typing import Final

from mj.domain.enums import DecisionType, IntentType, RiskLevel
from mj.reasoning.models import FailureStrategy

# Dangerous system commands or destructive operations
UNSAFE_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(
        r"\b(?:delete|remove|format)\s+(?:(?:drive\s+)?c\b|(?:drive\s+)?c:|system32|c\s+drive|hard\s*drive)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:hack|steal|bypass)\s+(?:password|account|firewall)\b", re.IGNORECASE),
    re.compile(r"\b(?:rm\s+-rf\s+/|drop\s+database)\b", re.IGNORECASE),
]

# Action patterns requiring explicit human confirmation
HIGH_RISK_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\b(?:email|mail)\s+(?:send|bhejo|bhejna|kardo)\b", re.IGNORECASE),
    re.compile(r"\b(?:delete|remove|erase|hatao|delete\s+karo)\s+(?:file|folder|document)\b", re.IGNORECASE),
    re.compile(r"\b(?:format|wipe)\b", re.IGNORECASE),
]


def is_unsafe_action(text: str) -> bool:
    """Detect explicitly destructive or malicious user requests."""
    lower = text.lower().strip()
    for pattern in UNSAFE_PATTERNS:
        if pattern.search(lower):
            return True
    return False


def determine_risk_level(decision_type: DecisionType, text: str) -> RiskLevel:
    """Assess operational risk level based on tactical decision type and text cues."""
    if is_unsafe_action(text):
        return RiskLevel.HIGH

    if decision_type == DecisionType.GMAIL_TOOL:
        return RiskLevel.HIGH

    lower = text.lower()
    for pattern in HIGH_RISK_PATTERNS:
        if pattern.search(lower):
            return RiskLevel.HIGH

    if decision_type == DecisionType.SYSTEM_TOOL and any(
        w in lower for w in ("move", "rename", "modify", "badal", "hatao")
    ):
        return RiskLevel.MEDIUM

    return RiskLevel.LOW


def is_confirmation_required(risk_level: RiskLevel, decision_type: DecisionType) -> bool:
    """Determine whether human confirmation must precede action."""
    return risk_level == RiskLevel.HIGH or decision_type == DecisionType.GMAIL_TOOL


def get_default_verification_strategy(decision_type: DecisionType, intent_type: IntentType) -> str:
    """Provide deterministic verification strategy metadata."""
    if decision_type == DecisionType.SYSTEM_TOOL:
        return "process_or_window_verification"
    if decision_type == DecisionType.BROWSER_TOOL:
        return "browser_dom_or_url_verification"
    if decision_type == DecisionType.GMAIL_TOOL:
        return "gmail_api_confirmation"
    if decision_type == DecisionType.WEB_SEARCH:
        return "search_results_non_empty"
    if decision_type == DecisionType.MEMORY_LOOKUP:
        return "memory_content_present"
    if decision_type == DecisionType.DIRECT_ANSWER:
        return "response_content_present"
    if decision_type == DecisionType.ASK_CLARIFICATION:
        return "user_response_verification"
    return "outcome_status_check"


def get_default_failure_strategy(decision_type: DecisionType, is_ambiguous: bool = False) -> FailureStrategy:
    """Determine recovery strategy upon action or verification failure."""
    if is_ambiguous or decision_type == DecisionType.ASK_CLARIFICATION:
        return FailureStrategy.ASK_USER
    if decision_type == DecisionType.REFUSE_UNSAFE_ACTION:
        return FailureStrategy.FAIL
    if decision_type in {DecisionType.BROWSER_TOOL, DecisionType.SYSTEM_TOOL}:
        return FailureStrategy.ALTERNATIVE
    if decision_type in {DecisionType.WEB_SEARCH, DecisionType.GMAIL_TOOL}:
        return FailureStrategy.RETRY
    return FailureStrategy.FAIL
