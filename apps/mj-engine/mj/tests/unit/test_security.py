"""Comprehensive unit and scenario tests for the Permission, Risk & Confirmation Engine (Phase 1 / Step 1.10)."""

from datetime import UTC, datetime, timedelta

import pytest

from mj.confirmation.models import ConfirmationItem
from mj.decision.models import RouteDecision, RouteType, TargetCapability
from mj.domain.enums import ConfirmationStatus, DecisionType, RiskLevel
from mj.security import (
    PermissionDecisionType,
    PermissionEngine,
    PermissionEvaluationInput,
    SideEffectType,
    UserSecurityPolicy,
)


@pytest.fixture
def engine() -> PermissionEngine:
    return PermissionEngine()


# ==========================================
# 1. LOW Risk Actions (Auto-Allow)
# ==========================================


def test_low_risk_action_allowed(engine: PermissionEngine):
    """'Notepad kholo' or 'system.open_application' is evaluated as LOW risk and ALLOWED."""
    inp = PermissionEvaluationInput(
        tool_name="system.open_application",
        target="Notepad",
        action_arguments={"app": "notepad.exe"},
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False
    assert decision.side_effect == SideEffectType.NO_SIDE_EFFECT


def test_web_search_low_risk_allowed(engine: PermissionEngine):
    """'web.search' is evaluated as LOW risk and ALLOWED."""
    inp = PermissionEvaluationInput(
        tool_name="web.search",
        target="Latest AI news",
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False


# ==========================================
# 2. MEDIUM Risk Actions (Policy-Driven)
# ==========================================


def test_medium_risk_default_allowed(engine: PermissionEngine):
    """'filesystem.create_folder' default policy allows without confirmation."""
    inp = PermissionEvaluationInput(
        tool_name="filesystem.create_folder",
        target="Downloads/MJ",
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.MEDIUM
    assert decision.requires_confirmation is False
    assert decision.side_effect == SideEffectType.REVERSIBLE_SIDE_EFFECT


def test_medium_risk_with_user_confirmation_policy(engine: PermissionEngine):
    """When user policy enables confirm_medium_risk, medium actions require confirmation."""
    user_policy = UserSecurityPolicy(confirm_medium_risk=True)
    inp = PermissionEvaluationInput(
        tool_name="filesystem.create_folder",
        target="Downloads/MJ",
        user_policy=user_policy,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.MEDIUM
    assert decision.requires_confirmation is True


# ==========================================
# 3. HIGH Risk Actions (Confirmation Required)
# ==========================================


def test_high_risk_delete_requires_confirmation(engine: PermissionEngine):
    """'filesystem.delete_file' and 'filesystem.delete_folder' require confirmation."""
    inp = PermissionEvaluationInput(
        tool_name="filesystem.delete_file",
        target="C:\\important\\data.csv",
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.requires_confirmation is True
    assert decision.side_effect == SideEffectType.IRREVERSIBLE_SIDE_EFFECT


def test_high_risk_gmail_requires_confirmation(engine: PermissionEngine):
    """'gmail.send' requires confirmation."""
    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Rahul <rahul@example.com>",
        action_arguments={"subject": "Meeting", "body": "Notes"},
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.requires_confirmation is True
    assert decision.side_effect == SideEffectType.EXTERNAL_COMMUNICATION


def test_high_risk_kill_process_requires_confirmation(engine: PermissionEngine):
    """'system.kill_process' requires confirmation."""
    inp = PermissionEvaluationInput(
        tool_name="system.kill_process",
        target="chrome.exe",
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.requires_confirmation is True


# ==========================================
# 4. Explicit DENY Policies
# ==========================================


def test_blacklisted_tool_denied(engine: PermissionEngine):
    """User policy blacklisting a tool results in explicit DENY."""
    user_policy = UserSecurityPolicy(denied_tools={"system.reboot", "system.format_disk"})
    inp = PermissionEvaluationInput(
        tool_name="system.reboot",
        user_policy=user_policy,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert decision.policy_id == "user_policy_blacklisted_tool"


def test_deny_destructive_actions_policy(engine: PermissionEngine):
    """User policy deny_destructive_actions denies all high-risk operations outright."""
    user_policy = UserSecurityPolicy(deny_destructive_actions=True)
    inp = PermissionEvaluationInput(
        tool_name="filesystem.delete_folder",
        target="C:\\Users\\Abhi\\Downloads\\old_stuff",
        user_policy=user_policy,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert decision.policy_id == "user_policy_deny_destructive"


def test_safe_refusal_route_denied(engine: PermissionEngine):
    """RouteDecision with SAFE_REFUSAL results in explicit DENY."""
    route = RouteDecision(
        route_type=RouteType.SAFE_REFUSAL,
        source_decision=DecisionType.REFUSE_UNSAFE_ACTION,
        target_capability=TargetCapability.SAFETY_GUARD,
        goal="Delete System32",
        reason="Refused unsafe action",
    )
    inp = PermissionEvaluationInput(route_decision=route)
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert decision.policy_id == "explicit_safe_refusal"


# ==========================================
# 5. Confirmation Binding & Approval Flow
# ==========================================


def test_valid_approved_confirmation_allows_execution(engine: PermissionEngine):
    """Valid APPROVED confirmation item unlocks execution with ALLOW decision."""
    conf = ConfirmationItem(
        confirmation_id="conf_123",
        task_id="task_1",
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email to Rahul",
        target="Rahul <rahul@example.com>",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        resolved_at=datetime.now(UTC),
        resolved_by="user",
    )

    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Rahul <rahul@example.com>",
        task_id="task_1",
        existing_confirmation=conf,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.policy_id == "user_confirmation_granted"
    assert decision.confirmation_id == "conf_123"


def test_rejected_confirmation_denies_execution(engine: PermissionEngine):
    """REJECTED confirmation results in DENY."""
    conf = ConfirmationItem(
        confirmation_id="conf_123",
        task_id="task_1",
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="Rahul",
        status=ConfirmationStatus.REJECTED,
        resolved_at=datetime.now(UTC),
    )

    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Rahul",
        task_id="task_1",
        existing_confirmation=conf,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert decision.policy_id == "invalid_confirmation_binding"


def test_expired_confirmation_denies_execution(engine: PermissionEngine):
    """EXPIRED confirmation results in DENY."""
    conf = ConfirmationItem(
        confirmation_id="conf_123",
        task_id="task_1",
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email",
        target="Rahul",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) - timedelta(seconds=10),  # Expired
    )

    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Rahul",
        task_id="task_1",
        existing_confirmation=conf,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert "expired" in decision.reason.lower()


def test_wrong_target_modified_action_rejected(engine: PermissionEngine):
    """Confirmation approved for Rahul cannot be used to email Amit."""
    conf = ConfirmationItem(
        confirmation_id="conf_123",
        task_id="task_1",
        tool_name="gmail.send",
        risk_level=RiskLevel.HIGH,
        title="Send Email",
        description="Send email to Rahul",
        target="Rahul <rahul@example.com>",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )

    # Attacker / modified input targets Amit instead of Rahul
    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Amit <amit@example.com>",
        task_id="task_1",
        existing_confirmation=conf,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert "target mismatch" in decision.reason.lower()


def test_wrong_tool_mismatch_rejected(engine: PermissionEngine):
    """Confirmation approved for create_folder cannot authorize delete_folder."""
    conf = ConfirmationItem(
        confirmation_id="conf_123",
        task_id="task_1",
        tool_name="filesystem.create_folder",
        risk_level=RiskLevel.MEDIUM,
        title="Create folder",
        description="Create folder",
        target="C:\\data",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )

    inp = PermissionEvaluationInput(
        tool_name="filesystem.delete_folder",
        target="C:\\data",
        task_id="task_1",
        existing_confirmation=conf,
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert "tool mismatch" in decision.reason.lower()


# ==========================================
# 6. Unknown Tool & Unknown Risk Protection
# ==========================================


def test_unknown_tool_protection(engine: PermissionEngine):
    """Unrecognized tool name is strictly DENIED (never auto-allowed)."""
    inp = PermissionEvaluationInput(
        tool_name="unregistered_custom_script_runner",
        target="C:\\malicious",
    )
    decision = engine.evaluate(inp)

    assert decision.decision == PermissionDecisionType.DENY
    assert decision.policy_id == "unknown_tool_protection"
    assert decision.risk_level == RiskLevel.HIGH


# ==========================================
# 7. Helper Confirmation Request Builder
# ==========================================


def test_create_confirmation_request_builder(engine: PermissionEngine):
    """Engine correctly builds ConfirmationCreateRequest from REQUIRE_CONFIRMATION decision."""
    inp = PermissionEvaluationInput(
        tool_name="gmail.send",
        target="Rahul <rahul@example.com>",
        action_arguments={"subject": "Invoices"},
        task_id="task_999",
    )
    decision = engine.evaluate(inp)

    conf_req = engine.create_confirmation_request(decision, inp, expires_in_seconds=600)

    assert conf_req is not None
    assert conf_req.tool_name == "gmail.send"
    assert conf_req.target == "Rahul <rahul@example.com>"
    assert conf_req.risk_level == RiskLevel.HIGH
    assert conf_req.expires_in_seconds == 600
    assert conf_req.task_id == "task_999"
