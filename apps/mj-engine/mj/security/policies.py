"""Deterministic policy evaluation engine and rule precedence enforcement."""

from mj.decision.models import RouteType
from mj.domain.enums import RiskLevel
from mj.security.confirmation import validate_confirmation_binding
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
    SideEffectType,
    UserSecurityPolicy,
)
from mj.security.risk import assess_tool_risk


class SecurityPolicyEvaluator:
    """Evaluates security rules, risk levels, and confirmation status in strict order of precedence."""

    def evaluate(self, input_data: PermissionEvaluationInput) -> PermissionDecision:
        """Evaluate permission for an action request and produce a strongly typed PermissionDecision."""
        user_policy = input_data.user_policy or UserSecurityPolicy()
        route = input_data.route_decision
        tool_name = input_data.tool_name
        target = input_data.target or (route.goal if route else "")

        # 1. Assess Risk and Side-Effects
        assessed_risk, side_effect, tool_policy = assess_tool_risk(
            tool_name=tool_name,
            route_decision=route,
            text_or_target=target,
            arguments=input_data.action_arguments,
        )

        # Apply custom risk override from user policy if defined
        if tool_name and tool_name in user_policy.custom_risk_overrides:
            assessed_risk = user_policy.custom_risk_overrides[tool_name]

        # =========================================================================
        # Precedence 1: Explicit DENY Rules
        # =========================================================================
        # 1a. Safe Refusal route from upstream
        if route and route.route_type == RouteType.SAFE_REFUSAL:
            return PermissionDecision(
                decision=PermissionDecisionType.DENY,
                risk_level=RiskLevel.HIGH,
                requires_confirmation=False,
                policy_id="explicit_safe_refusal",
                reason=f"Action explicitly denied due to safety refusal: '{route.goal}'",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=side_effect,
            )

        # 1b. User Blacklisted Tools
        if tool_name and tool_name in user_policy.denied_tools:
            return PermissionDecision(
                decision=PermissionDecisionType.DENY,
                risk_level=assessed_risk,
                requires_confirmation=False,
                policy_id="user_policy_blacklisted_tool",
                reason=f"Tool '{tool_name}' is explicitly denied by user security policy.",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=side_effect,
            )

        # 1c. User Policy Deny Destructive Actions
        if user_policy.deny_destructive_actions and assessed_risk == RiskLevel.HIGH:
            return PermissionDecision(
                decision=PermissionDecisionType.DENY,
                risk_level=RiskLevel.HIGH,
                requires_confirmation=False,
                policy_id="user_policy_deny_destructive",
                reason=f"High-risk action '{tool_name or target}' blocked by user policy 'deny_destructive_actions'.",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=side_effect,
            )

        # =========================================================================
        # Precedence 2: Unknown Tool Protection (Never auto-allow unknown tools!)
        # =========================================================================
        if tool_name and tool_policy is None:
            return PermissionDecision(
                decision=PermissionDecisionType.DENY,
                risk_level=RiskLevel.HIGH,
                requires_confirmation=False,
                policy_id="unknown_tool_protection",
                reason=f"Tool '{tool_name}' is unrecognized in the security registry and cannot be authorized.",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=SideEffectType.UNKNOWN,
            )

        # =========================================================================
        # Precedence 3: User Confirmation Token & Binding Validation
        # =========================================================================
        if input_data.existing_confirmation is not None:
            is_valid, bind_reason = validate_confirmation_binding(
                confirmation=input_data.existing_confirmation,
                input_data=input_data,
            )
            if is_valid:
                return PermissionDecision(
                    decision=PermissionDecisionType.ALLOW,
                    risk_level=assessed_risk,
                    requires_confirmation=False,
                    policy_id="user_confirmation_granted",
                    reason=f"Action '{tool_name or target}' explicitly authorized by user approval.",
                    tool_name=tool_name,
                    task_id=input_data.task_id,
                    step_id=input_data.step_id,
                    confirmation_id=input_data.existing_confirmation.confirmation_id,
                    side_effect=side_effect,
                    expires_at=input_data.existing_confirmation.expires_at,
                )
            else:
                return PermissionDecision(
                    decision=PermissionDecisionType.DENY,
                    risk_level=assessed_risk,
                    requires_confirmation=False,
                    policy_id="invalid_confirmation_binding",
                    reason=f"Confirmation rejected: {bind_reason}",
                    tool_name=tool_name,
                    task_id=input_data.task_id,
                    step_id=input_data.step_id,
                    confirmation_id=input_data.existing_confirmation.confirmation_id,
                    side_effect=side_effect,
                )

        # =========================================================================
        # Precedence 4: High-Risk & File Collision Confirmation Gate
        # =========================================================================
        # Check for destination collision in file operations
        if (
            tool_name in ("system.file_operations", "system.rename_file", "system.copy_file", "system.move_file")
            and input_data.action_arguments
            and input_data.existing_confirmation is None
        ):
            from pathlib import Path
            from mj.tools.system.files.validator import FileOperationValidator

            validator = FileOperationValidator()
            src_val = input_data.action_arguments.get("source") or input_data.action_arguments.get("src")
            dst_val = (
                input_data.action_arguments.get("destination")
                or input_data.action_arguments.get("dst")
                or input_data.action_arguments.get("dest")
            )
            op_val = input_data.action_arguments.get("operation") or "copy"
            if isinstance(op_val, str) and op_val.lower() not in ("delete", "del"):
                if src_val and dst_val:
                    try:
                        _, resolved_dst = validator.validate_operation(
                            operation=op_val,
                            source_raw=str(src_val),
                            destination_raw=str(dst_val),
                            overwrite_authorized=True,  # Test resolution only
                        )
                        if resolved_dst and resolved_dst.exists():
                            return PermissionDecision(
                                decision=PermissionDecisionType.REQUIRE_CONFIRMATION,
                                risk_level=RiskLevel.HIGH,
                                requires_confirmation=True,
                                policy_id="destination_collision_overwrite_confirmation_required",
                                reason=(
                                    f"Destination '{resolved_dst}' already exists. Overwrite will permanently replace "
                                    f"existing file data and requires explicit user confirmation."
                                ),
                                tool_name=tool_name,
                                task_id=input_data.task_id,
                                step_id=input_data.step_id,
                                side_effect=SideEffectType.IRREVERSIBLE_SIDE_EFFECT,
                            )
                    except Exception:
                        pass

        is_high_risk = assessed_risk == RiskLevel.HIGH
        requires_high_conf = user_policy.always_confirm_high_risk and is_high_risk

        if is_high_risk or (tool_policy and tool_policy.confirmation_required) or requires_high_conf:
            return PermissionDecision(
                decision=PermissionDecisionType.REQUIRE_CONFIRMATION,
                risk_level=RiskLevel.HIGH,
                requires_confirmation=True,
                policy_id="high_risk_confirmation_required",
                reason=f"High-risk action '{tool_name or target}' requires explicit user confirmation.",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=side_effect,
            )


        # =========================================================================
        # Precedence 5: Medium-Risk Policy Confirmation Gate (Configurable)
        # =========================================================================
        if assessed_risk == RiskLevel.MEDIUM and user_policy.confirm_medium_risk:
            return PermissionDecision(
                decision=PermissionDecisionType.REQUIRE_CONFIRMATION,
                risk_level=RiskLevel.MEDIUM,
                requires_confirmation=True,
                policy_id="medium_risk_user_confirmation_required",
                reason=f"Medium-risk action '{tool_name or target}' requires confirmation under active user policy.",
                tool_name=tool_name,
                task_id=input_data.task_id,
                step_id=input_data.step_id,
                side_effect=side_effect,
            )

        # =========================================================================
        # Precedence 6: Default Safe Policy (ALLOW for Low/Medium non-destructive)
        # =========================================================================
        return PermissionDecision(
            decision=PermissionDecisionType.ALLOW,
            risk_level=assessed_risk,
            requires_confirmation=False,
            policy_id="default_safe_allow",
            reason=f"Action '{tool_name or target}' evaluated as {assessed_risk.value} risk and allowed by policy.",
            tool_name=tool_name,
            task_id=input_data.task_id,
            step_id=input_data.step_id,
            side_effect=side_effect,
        )
