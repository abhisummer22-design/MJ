"""Domain model for reasoning decisions and action planning strategy."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import DecisionType, RiskLevel
from mj.domain.intent import Intent


class ReasoningDecision(BaseModel):
    """Structured decision output produced by orchestrator reasoning engine."""

    decision_type: DecisionType = Field(..., description="High-level tactical decision type")
    goal: str = Field(..., min_length=1, description="Primary goal or objective for this turn")
    intent: Intent | None = Field(default=None, description="Associated classified user intent")
    entities: dict[str, Any] = Field(default_factory=dict, description="Extracted actionable entities")
    context_required: bool = Field(default=False, description="Indicates if conversation context is required")
    memory_required: bool = Field(default=False, description="Indicates if long-term memory retrieval is needed")
    tools_required: list[str] = Field(default_factory=list, description="List of tool names required for execution")
    plan_required: bool = Field(default=False, description="Indicates if multi-step decomposition is necessary")
    risk_level: RiskLevel = Field(default=RiskLevel.LOW, description="Assessed operational risk level")
    confirmation_required: bool = Field(default=False, description="Whether human confirmation must precede action")
    verification_strategy: str | None = Field(
        default=None,
        description="Strategy or tool for validating action success post-execution",
    )
    failure_strategy: str | None = Field(
        default=None,
        description="Fallback or recovery strategy upon execution failure",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Reasoning evaluation confidence [0.0 - 1.0]",
    )
    reasoning_summary: str | None = Field(
        default=None,
        description="Concise human-readable rationale of the decision",
    )
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of decision generation")
