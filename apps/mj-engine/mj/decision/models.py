"""Domain and data transfer models for the Decision & Intent Routing Engine."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now
from mj.domain.enums import DecisionType, RiskLevel


class RouteType(str, Enum):
    """High-level tactical execution or response route."""

    DIRECT_RESPONSE = "DIRECT_RESPONSE"
    MEMORY_RESPONSE = "MEMORY_RESPONSE"
    WEB_SEARCH = "WEB_SEARCH"
    SYSTEM_ACTION = "SYSTEM_ACTION"
    BROWSER_ACTION = "BROWSER_ACTION"
    GMAIL_ACTION = "GMAIL_ACTION"
    TASK = "TASK"
    CLARIFICATION = "CLARIFICATION"
    SAFE_REFUSAL = "SAFE_REFUSAL"
    ERROR = "ERROR"


class TargetCapability(str, Enum):
    """Operational capability domain handling the routed decision."""

    DIRECT_CHAT = "direct_chat"
    MEMORY = "memory"
    WEB_SEARCH = "web_search"
    APPLICATION_CONTROL = "application_control"
    FILESYSTEM = "filesystem"
    AUDIO = "audio"
    DISPLAY = "display"
    PROCESS_MONITORING = "process_monitoring"
    BROWSER = "browser"
    GMAIL = "gmail"
    TASK_ORCHESTRATION = "task_orchestration"
    CLARIFICATION_HANDLER = "clarification_handler"
    SAFETY_GUARD = "safety_guard"
    UNKNOWN = "unknown"


class RoutePriority(str, Enum):
    """Execution dispatch priority."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RouteDecision(BaseModel):
    """Strongly-typed tactical route decision produced by the Decision Engine."""

    route_type: RouteType = Field(..., description="Tactical route classification")
    source_decision: DecisionType = Field(..., description="Originating reasoning decision type")
    target_capability: TargetCapability = Field(..., description="Target subsystem capability")
    goal: str = Field(..., min_length=1, description="Synthesized user goal")
    requires_task: bool = Field(default=False, description="Whether multi-step task engine is required")
    requires_confirmation: bool = Field(default=False, description="Whether human confirmation must precede action")
    requires_memory: bool = Field(default=False, description="Whether memory retrieval is required")
    requires_web: bool = Field(default=False, description="Whether live web retrieval is required")
    requires_clarification: bool = Field(default=False, description="Whether user clarification is required")
    risk_level: RiskLevel = Field(default=RiskLevel.LOW, description="Operational risk level")
    priority: RoutePriority = Field(default=RoutePriority.NORMAL, description="Route dispatch priority")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Routing confidence score [0.0 - 1.0]")
    reason: str = Field(..., min_length=1, description="Concise operational reason for routing choice")
    extracted_entities: dict[str, Any] = Field(default_factory=dict, description="Extracted actionable entities")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary route metadata")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of route generation")
