"""Core PermissionEngine coordinating policy evaluation, risk classification, and confirmation gates."""

from mj.confirmation.models import ConfirmationCreateRequest
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
)
from mj.security.policies import SecurityPolicyEvaluator


class PermissionEngine:
    """Security and authorization policy engine determining execution clearance."""

    def __init__(self, evaluator: SecurityPolicyEvaluator | None = None) -> None:
        self.evaluator = evaluator or SecurityPolicyEvaluator()

    def evaluate(self, input_data: PermissionEvaluationInput) -> PermissionDecision:
        """Evaluate an action or route decision against all security rules and policies.

        CRITICAL: This method never executes any actions, shell commands, or tools.
        """
        return self.evaluator.evaluate(input_data)

    def create_confirmation_request(
        self,
        decision: PermissionDecision,
        input_data: PermissionEvaluationInput,
        expires_in_seconds: int = 300,
    ) -> ConfirmationCreateRequest | None:
        """Helper to construct a ConfirmationCreateRequest when decision is REQUIRE_CONFIRMATION."""
        if (
            decision.decision_type
            if hasattr(decision, "decision_type")
            else decision.decision != PermissionDecisionType.REQUIRE_CONFIRMATION
        ):
            return None

        route = input_data.route_decision
        tool_name = input_data.tool_name or (route.target_capability.value if route else "unknown_tool")
        target = input_data.target or (route.goal if route else "Unknown Target")
        title = f"Authorize {tool_name}"
        desc = decision.reason

        return ConfirmationCreateRequest(
            tool_name=tool_name,
            risk_level=decision.risk_level,
            title=title,
            description=desc,
            target=target,
            arguments=input_data.action_arguments,
            task_id=input_data.task_id,
            step_id=input_data.step_id,
            expires_in_seconds=expires_in_seconds,
            metadata={"policy_id": decision.policy_id},
        )
