"""Routing policies, capability resolution, and precedence logic."""

from mj.decision.models import RoutePriority, RouteType, TargetCapability
from mj.domain.enums import DecisionType, RiskLevel
from mj.domain.reasoning import ReasoningDecision


def resolve_system_target_capability(text: str, entities: dict[str, str]) -> TargetCapability:
    """Determine specific system capability domain from text and entities."""
    lower = text.lower()

    # 1. Audio / Volume
    if any(w in lower for w in ("volume", "aawaaz", "sound", "mute", "unmute")):
        return TargetCapability.AUDIO

    # 2. Display / Brightness
    if any(w in lower for w in ("brightness", "screen", "display")):
        return TargetCapability.DISPLAY

    # 3. Filesystem / Folder / File
    if (
        any(w in lower for w in ("folder", "file", "directory", "downloads", "desktop", "documents"))
        or "folder" in entities
    ):
        return TargetCapability.FILESYSTEM

    # 4. Process Monitoring
    if any(w in lower for w in ("task manager", "cpu", "memory usage", "processes")):
        return TargetCapability.PROCESS_MONITORING

    # 5. Default Application Control
    return TargetCapability.APPLICATION_CONTROL


def map_decision_to_route_type(decision_type: DecisionType) -> tuple[RouteType, TargetCapability]:
    """Map core domain DecisionType to standard RouteType and TargetCapability."""
    mapping: dict[DecisionType, tuple[RouteType, TargetCapability]] = {
        DecisionType.DIRECT_ANSWER: (RouteType.DIRECT_RESPONSE, TargetCapability.DIRECT_CHAT),
        DecisionType.MEMORY_LOOKUP: (RouteType.MEMORY_RESPONSE, TargetCapability.MEMORY),
        DecisionType.WEB_SEARCH: (RouteType.WEB_SEARCH, TargetCapability.WEB_SEARCH),
        DecisionType.SYSTEM_TOOL: (RouteType.SYSTEM_ACTION, TargetCapability.APPLICATION_CONTROL),
        DecisionType.BROWSER_TOOL: (RouteType.BROWSER_ACTION, TargetCapability.BROWSER),
        DecisionType.GMAIL_TOOL: (RouteType.GMAIL_ACTION, TargetCapability.GMAIL),
        DecisionType.MULTI_STEP_TASK: (RouteType.TASK, TargetCapability.TASK_ORCHESTRATION),
        DecisionType.ASK_CLARIFICATION: (RouteType.CLARIFICATION, TargetCapability.CLARIFICATION_HANDLER),
        DecisionType.REFUSE_UNSAFE_ACTION: (RouteType.SAFE_REFUSAL, TargetCapability.SAFETY_GUARD),
    }
    return mapping.get(decision_type, (RouteType.ERROR, TargetCapability.UNKNOWN))


def determine_route_priority(decision: ReasoningDecision) -> RoutePriority:
    """Assign dispatch priority based on safety risk, task, or user command."""
    if decision.decision_type == DecisionType.REFUSE_UNSAFE_ACTION:
        return RoutePriority.CRITICAL
    if decision.risk_level == RiskLevel.HIGH:
        return RoutePriority.HIGH
    if decision.plan_required:
        return RoutePriority.NORMAL
    return RoutePriority.NORMAL
