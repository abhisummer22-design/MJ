from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import RiskLevel, SideEffectType


class PermissionDecisionType(str, Enum):
    """Authorization decision outcome."""

    ALLOW = "ALLOW"
    REQUIRE_CONFIRMATION = "REQUIRE_CONFIRMATION"
    DENY = "DENY"


class ToolPolicy(BaseModel):
    """Security metadata and constraints for a specific tool."""

    tool_name: str = Field(..., min_length=1)
    risk_level: RiskLevel = Field(default=RiskLevel.LOW)
    side_effect: SideEffectType = Field(default=SideEffectType.NO_SIDE_EFFECT)
    confirmation_required: bool = Field(default=False)
    allowed: bool = Field(default=True)
    description: str = Field(default="")
    policy_id: str = Field(default="default_tool_policy")


class UserSecurityPolicy(BaseModel):
    """Configurable user security preferences and overrides."""

    always_confirm_high_risk: bool = Field(default=True, description="Always enforce confirmation on HIGH risk")
    confirm_medium_risk: bool = Field(default=False, description="Require confirmation for MEDIUM risk actions")
    allow_low_risk: bool = Field(default=True, description="Allow LOW risk actions automatically")
    deny_destructive_actions: bool = Field(default=False, description="Explicitly deny all destructive operations")
    denied_tools: set[str] = Field(default_factory=set, description="Explicitly blacklisted tool names")
    custom_risk_overrides: dict[str, RiskLevel] = Field(default_factory=dict, description="Custom tool risk overrides")


class PermissionDecision(BaseModel):
    """Strongly typed permission decision output."""

    decision: PermissionDecisionType = Field(
        ..., description="Authorization outcome: ALLOW, REQUIRE_CONFIRMATION, DENY"
    )
    risk_level: RiskLevel = Field(..., description="Assessed operational risk")
    requires_confirmation: bool = Field(default=False, description="Whether confirmation gate is active")
    policy_id: str = Field(..., description="Identifier of the rule or policy governing this decision")
    reason: str = Field(..., min_length=1, description="Concise operational security reason")
    tool_name: str | None = Field(default=None, description="Tool name evaluated")
    task_id: str | None = Field(default=None, description="Task ID if applicable")
    step_id: str | None = Field(default=None, description="Step ID if applicable")
    confirmation_id: str | None = Field(default=None, description="Confirmation ID if requirement was triggered")
    side_effect: SideEffectType = Field(default=SideEffectType.NO_SIDE_EFFECT, description="Classified side-effect")
    evaluated_at: datetime = Field(default_factory=utc_now, description="Timestamp of evaluation")
    expires_at: datetime | None = Field(default=None, description="Expiration of decision authorization")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Auditable metadata (strictly secret-free)")


from mj.confirmation.models import ConfirmationItem
from mj.decision.models import RouteDecision


class PermissionEvaluationInput(BaseModel):
    """Complete context payload evaluated by the PermissionEngine."""

    route_decision: RouteDecision | None = Field(default=None, description="Tactical route decision")
    tool_name: str | None = Field(default=None, description="Specific tool being invoked")
    target: str | None = Field(default=None, description="Target resource, file, or recipient")
    action_arguments: dict[str, Any] = Field(default_factory=dict, description="Tool execution arguments")
    user_policy: UserSecurityPolicy | None = Field(default=None, description="Active user security preferences")
    existing_confirmation: ConfirmationItem | None = Field(
        default=None, description="Associated confirmation item if present"
    )
    task_id: str | None = Field(default=None, description="Associated Task ID")
    step_id: str | None = Field(default=None, description="Associated Step ID")
    principal: str = Field(default="local_user", description="Acting user principal/scope")
