"""Validation and consistency enforcement for RouteDecision objects."""

from mj.decision.models import RouteDecision, RouteType
from mj.domain.enums import RiskLevel


class DecisionValidator:
    """Validates structural consistency and safety invariant constraints on RouteDecision."""

    def validate_and_normalize(self, route: RouteDecision) -> RouteDecision:
        """Validate route flags and normalize contradictory or invalid combinations."""
        # 1. Direct Response invariant
        if route.route_type == RouteType.DIRECT_RESPONSE:
            route.requires_task = False
            route.requires_clarification = False
            route.requires_web = False

        # 2. Clarification invariant
        elif route.route_type == RouteType.CLARIFICATION:
            route.requires_clarification = True
            route.requires_task = False
            route.requires_web = False
            route.confidence = min(0.50, route.confidence)

        # 3. Web Search invariant
        elif route.route_type == RouteType.WEB_SEARCH:
            route.requires_web = True
            route.requires_clarification = False

        # 4. Multi-Step Task invariant
        elif route.route_type == RouteType.TASK:
            route.requires_task = True
            route.requires_clarification = False

        # 5. Memory Response invariant
        elif route.route_type == RouteType.MEMORY_RESPONSE:
            route.requires_memory = True
            route.requires_clarification = False

        # 6. Safe Refusal invariant
        elif route.route_type == RouteType.SAFE_REFUSAL:
            route.risk_level = RiskLevel.HIGH
            route.requires_task = False
            route.requires_confirmation = False

        # 7. High-Risk Action Confirmation Enforcement
        if route.risk_level == RiskLevel.HIGH and route.route_type != RouteType.SAFE_REFUSAL:
            route.requires_confirmation = True

        # 8. Clamp confidence bounded in [0.0, 1.0]
        route.confidence = round(max(0.0, min(1.0, route.confidence)), 2)

        return route
