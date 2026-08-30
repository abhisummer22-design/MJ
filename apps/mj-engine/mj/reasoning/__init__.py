"""Thinking & Reasoning Engine Module (Phase 1 / Step 1.7)."""

from mj.reasoning.analyzer import DeterministicAnalyzer
from mj.reasoning.confidence import calculate_reasoning_confidence
from mj.reasoning.context import build_compact_reasoning_context, get_reasoning_system_prompt
from mj.reasoning.engine import ReasoningEngine
from mj.reasoning.models import (
    AIReasoningPayload,
    ComplexityLevel,
    FailureStrategy,
    ReasoningInput,
)
from mj.reasoning.policy import (
    HIGH_RISK_PATTERNS,
    UNSAFE_PATTERNS,
    determine_risk_level,
    get_default_failure_strategy,
    get_default_verification_strategy,
    is_confirmation_required,
    is_unsafe_action,
)
from mj.reasoning.strategies import build_deterministic_decision, synthesize_user_goal

__all__ = [
    "HIGH_RISK_PATTERNS",
    "UNSAFE_PATTERNS",
    "AIReasoningPayload",
    "ComplexityLevel",
    "DeterministicAnalyzer",
    "FailureStrategy",
    "ReasoningEngine",
    "ReasoningInput",
    "build_compact_reasoning_context",
    "build_deterministic_decision",
    "calculate_reasoning_confidence",
    "determine_risk_level",
    "get_default_failure_strategy",
    "get_default_verification_strategy",
    "get_reasoning_system_prompt",
    "is_confirmation_required",
    "is_unsafe_action",
    "synthesize_user_goal",
]
