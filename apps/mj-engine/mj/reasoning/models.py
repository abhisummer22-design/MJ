"""Data transfer and input models for the Thinking & Reasoning Engine."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.enums import DecisionType, IntentType, RiskLevel
from mj.entities.models import ResolvedRequest
from mj.nlp.models import NormalizedInput
from mj.working_context.models import WorkingContext


class ComplexityLevel(str, Enum):
    """Complexity classification for goal execution."""

    SIMPLE = "SIMPLE"
    COMPLEX = "COMPLEX"


class FailureStrategy(str, Enum):
    """Tactical recovery strategies upon action or execution failure."""

    RETRY = "RETRY"
    ALTERNATIVE = "ALTERNATIVE"
    ASK_USER = "ASK_USER"
    FAIL = "FAIL"
    CANCEL = "CANCEL"


class ReasoningInput(BaseModel):
    """Input payload bundling all perceptual and contextual layers for reasoning."""

    normalized_input: NormalizedInput = Field(..., description="Normalized NLP user input")
    working_context: WorkingContext | None = Field(default=None, description="Short-term working context")
    resolved_request: ResolvedRequest | None = Field(default=None, description="Extracted & resolved entities")
    relevant_memories: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Retrieved relevant long-term memories",
    )
    current_task: Any | None = Field(default=None, description="Active task if any")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary reasoning metadata")


class AIReasoningPayload(BaseModel):
    """Validated structured schema required from AI-assisted reasoning responses."""

    goal: str = Field(..., min_length=1, description="Extracted user goal")
    decision_type: DecisionType = Field(..., description="Tactical decision type")
    intent_type: IntentType = Field(default=IntentType.UNKNOWN, description="Classified intent type")
    complexity: ComplexityLevel = Field(default=ComplexityLevel.SIMPLE, description="Complexity level")
    plan_required: bool = Field(default=False, description="Whether multi-step planning is required")
    tools_required: list[str] = Field(default_factory=list, description="Tool names required")
    risk_level: RiskLevel = Field(default=RiskLevel.LOW, description="Operational risk level")
    confirmation_required: bool = Field(default=False, description="Whether user confirmation is required")
    verification_strategy: str | None = Field(default=None, description="Strategy to verify outcome")
    failure_strategy: FailureStrategy = Field(default=FailureStrategy.FAIL, description="Recovery strategy")
    confidence: float = Field(default=0.9, ge=0.0, le=1.0, description="Reasoning confidence score [0.0 - 1.0]")
    reasoning_summary: str | None = Field(default=None, description="Concise human-readable rationale")
