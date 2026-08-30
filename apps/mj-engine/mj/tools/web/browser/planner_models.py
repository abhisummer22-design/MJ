"""Domain and data transfer models for Browser Goal Planning and Multi-Step Execution (Phase 2.18)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.tools.web.browser.grounding_models import GroundingResult, utc_now


class PlanStatus(str, Enum):
    """Execution status of a high-level browser goal plan."""

    PLANNING = "PLANNING"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    REPLANNING = "REPLANNING"
    LOOP_DETECTED = "LOOP_DETECTED"
    INTERRUPTED = "INTERRUPTED"


class StepStatus(str, Enum):
    """Execution status of an individual step in a browser plan."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class BrowserPlanStep(BaseModel):
    """Discrete, verified step within a multi-step browser goal plan."""

    step_id: str = Field(..., description="Unique step identifier")
    sequence: int = Field(..., ge=1, description="1-indexed execution order")
    description: str = Field(..., description="Human-readable step intent")
    tool_name: str = Field(..., description="Registered browser tool name (e.g. browser.navigate, browser.click)")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Validated arguments for the tool")
    expected_state: str = Field(..., description="Expected observable post-condition")
    timeout_seconds: float = Field(default=20.0, ge=1.0, le=60.0, description="Step timeout")
    status: StepStatus = Field(default=StepStatus.PENDING, description="Execution status")
    grounding: GroundingResult | None = Field(default=None, description="Grounding outcome if element-targeted")
    result: dict[str, Any] | None = Field(default=None, description="Tool execution outcome payload")
    verification_passed: bool = Field(default=False, description="Whether post-condition verification succeeded")
    verification_evidence: str = Field(default="", description="Evidence supporting verification")
    retry_count: int = Field(default=0, ge=0, description="Count of retries executed for this step")
    error: str | None = Field(default=None, description="Error message if step failed")


class BrowserPlan(BaseModel):
    """Complete multi-step browser plan to achieve a high-level user goal."""

    plan_id: str = Field(..., description="Unique plan identifier")
    goal: str = Field(..., min_length=1, description="Synthesized user goal")
    session_id: str = Field(default="default", description="Browser session ID")
    steps: list[BrowserPlanStep] = Field(default_factory=list, description="Ordered action steps")
    current_step_index: int = Field(default=0, ge=0, description="Index of step currently executing")
    status: PlanStatus = Field(default=PlanStatus.PLANNING, description="Plan lifecycle status")
    max_steps: int = Field(default=10, ge=1, le=25, description="Maximum step limit before auto-abortion")
    max_replans: int = Field(default=3, ge=0, le=10, description="Maximum re-plan cycles allowed")
    replans_count: int = Field(default=0, ge=0, description="Re-plan cycles executed")
    state_signatures: list[str] = Field(default_factory=list, description="Observed state signatures for loop detection")
    summary: str = Field(default="", description="Final summary of plan outcome")
    error: str | None = Field(default=None, description="Failure reason if plan failed")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of plan creation")
    updated_at: datetime = Field(default_factory=utc_now, description="Timestamp of last update")

    @property
    def current_step(self) -> BrowserPlanStep | None:
        if 0 <= self.current_step_index < len(self.steps):
            return self.steps[self.current_step_index]
        return None

    @property
    def is_terminal(self) -> bool:
        return self.status in (PlanStatus.COMPLETED, PlanStatus.FAILED, PlanStatus.CANCELLED, PlanStatus.LOOP_DETECTED, PlanStatus.INTERRUPTED)
