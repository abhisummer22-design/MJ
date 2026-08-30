"""Deterministic Diagnosis Engine for Self-Healing and Failure Recovery (Phase 2.14)."""

from typing import Any

from mj.domain.enums import RiskLevel, VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.recovery.classifier import FailureClassifier
from mj.recovery.models import DiagnosisResult, FailureClass, RecoveryStrategy
from mj.security.models import SideEffectType
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.verification.models import VerificationResult


class DiagnosisEngine:
    """Evaluates failures and determines deterministic recoverability and candidate strategies."""

    def __init__(
        self,
        classifier: FailureClassifier | None = None,
        registry: ToolRegistry | None = None,
    ) -> None:
        self.classifier = classifier or FailureClassifier()
        self.registry = registry or get_default_tool_registry()

    def is_action_idempotent(self, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
        """Determine if a tool invocation is safe to re-execute without unintended side effects."""
        args = arguments or {}

        # 1. Mock, Test, Integration, & E2E Tools for Testing
        if tool_name.startswith(("mock.", "integration.", "e2e.", "test.")):
            return True

        # 2. Check ToolRegistry if tool is registered
        if self.registry and self.registry.has(tool_name):
            try:
                tool_instance = self.registry.get(tool_name)
                if hasattr(tool_instance, "side_effect") and tool_instance.side_effect == SideEffectType.NO_SIDE_EFFECT:
                    return True
            except Exception:  # noqa: BLE001
                pass

        # 3. Strictly Read-Only / Query Tools
        if tool_name in {
            "system.search_files",
            "system.get_system_info",
            "web.search",
            "web.browse",
            "browser.edge",
            "browser.chrome",
        }:
            return True

        # 4. Process Monitor & System Overview
        if tool_name in {"system.process_monitor", "system.system_overview"}:
            return True

        # 5. Window Control
        if tool_name == "system.window_control":
            action = str(args.get("action", "")).lower()
            if action in {"list", "active", "find", "focus", "minimize", "maximize", "restore", "snap"}:
                return True
            if action == "close":
                return False
            return False

        # 6. Volume Control
        if tool_name == "system.volume_control":
            action = str(args.get("action", "")).lower()
            if action in {"get", "mute", "unmute", "set"}:
                return True
            if action in {"increase", "decrease"}:
                return False
            return False

        # 7. Brightness Control
        if tool_name == "system.brightness_control":
            action = str(args.get("action", "")).lower()
            if action in {"get", "set"}:
                return True
            if action in {"increase", "decrease"}:
                return False
            return False

        # 8. Application Launch
        if tool_name in {"system.open_application", "system.open_explorer"}:
            return True

        # 9. File Operations (Rename, Move, Copy, Delete are NOT idempotent)
        if tool_name == "system.file_operations":
            return False

        # 10. Create Folder (Mutating)
        if tool_name == "system.create_folder":
            return False

        return False

    def diagnose(
        self,
        tool_call: ToolCall | None = None,
        tool_result: ToolResult | None = None,
        verification: VerificationResult | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> DiagnosisResult:
        """Perform a deterministic root-cause diagnosis and strategy selection."""
        tool_name = tool_call.tool_name if tool_call else (tool_result.tool_name if tool_result else "unknown")
        args = tool_call.arguments if tool_call else {}

        # 1. Classify failure category
        failure_class = self.classifier.classify(
            tool_result=tool_result,
            verification=verification,
            error_code=error_code,
            error_message=error_message,
        )

        is_idempotent = self.is_action_idempotent(tool_name, args)

        # 2. Strict Non-Recoverable Classes
        if failure_class in {
            FailureClass.PERMISSION,
            FailureClass.SECURITY_FAILURE,
            FailureClass.POLICY_DENIED,
        }:
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=False,
                candidate_strategies=[RecoveryStrategy.ABORT],
                recommended_strategy=RecoveryStrategy.ABORT,
                requires_user=True,
                risk_level=RiskLevel.HIGH,
                is_idempotent=is_idempotent,
                reason="Permission or security policy denied action. Self-healing cannot bypass authorization.",
                confidence=1.0,
            )

        if failure_class == FailureClass.USER_CANCELLED:
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=False,
                candidate_strategies=[RecoveryStrategy.ABORT],
                recommended_strategy=RecoveryStrategy.ABORT,
                requires_user=False,
                risk_level=RiskLevel.LOW,
                is_idempotent=is_idempotent,
                reason="Operation was cancelled by user.",
                confidence=1.0,
            )

        if failure_class in {
            FailureClass.INVALID_INPUT,
            FailureClass.INVALID_ARGUMENT,
            FailureClass.USER_AMBIGUITY,
            FailureClass.AUTHENTICATION,
        }:
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=False,
                candidate_strategies=[RecoveryStrategy.ASK_USER],
                recommended_strategy=RecoveryStrategy.ASK_USER,
                requires_user=True,
                risk_level=RiskLevel.MEDIUM,
                is_idempotent=is_idempotent,
                reason=f"Failure '{failure_class.value}' requires user clarification or corrected parameters.",
                confidence=1.0,
            )

        # 3. File Operation Failures & Uncertain State
        if tool_name == "system.file_operations":
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=True,
                candidate_strategies=[RecoveryStrategy.FILE_INSPECTION, RecoveryStrategy.ASK_USER],
                recommended_strategy=RecoveryStrategy.FILE_INSPECTION,
                requires_user=False,
                risk_level=RiskLevel.MEDIUM,
                is_idempotent=False,
                reason="Filesystem operation uncertain; performing non-destructive state inspection before retry.",
                confidence=0.95,
            )

        # 4. State Convergence / Verification Delay (Window, Audio, Display, Process)
        if failure_class in {FailureClass.STATE_NOT_READY, FailureClass.VERIFICATION_NOT_CONVERGED} or (
            verification and verification.status == VerificationStatus.TIMEOUT
        ):
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=True,
                candidate_strategies=[RecoveryStrategy.REOBSERVE, RecoveryStrategy.BOUNDED_RETRY],
                recommended_strategy=RecoveryStrategy.REOBSERVE,
                requires_user=False,
                risk_level=RiskLevel.LOW,
                is_idempotent=is_idempotent,
                reason="Verification not converged; state delay detected. Safe re-observation recommended.",
                confidence=0.9,
            )

        # 5. Stale State / Handle Stale (Window, Telemetry)
        if failure_class == FailureClass.STALE_STATE:
            if tool_name == "system.window_control":
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.RE_RESOLVE_TARGET, RecoveryStrategy.REOBSERVE],
                    recommended_strategy=RecoveryStrategy.RE_RESOLVE_TARGET,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=is_idempotent,
                    reason="Window target or handle is stale; re-discovery and re-resolution recommended.",
                    confidence=0.95,
                )
            if tool_name in {"system.system_overview", "system.process_monitor"}:
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.REFRESH_STATE],
                    recommended_strategy=RecoveryStrategy.REFRESH_STATE,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=True,
                    reason="System telemetry snapshot is stale; refreshing observation recommended.",
                    confidence=1.0,
                )

        # 6. Transient / Timeout / Network / Resource Contention
        if failure_class in {
            FailureClass.TIMEOUT,
            FailureClass.TRANSIENT,
            FailureClass.NETWORK,
            FailureClass.RESOURCE_CONTENTION,
            FailureClass.PROVIDER_FAILURE,
        }:
            if is_idempotent:
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.BOUNDED_RETRY, RecoveryStrategy.REOBSERVE],
                    recommended_strategy=RecoveryStrategy.BOUNDED_RETRY,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=True,
                    reason=f"Transient {failure_class.value} on idempotent tool '{tool_name}'; bounded retry permitted.",
                    confidence=0.9,
                )
            # If not idempotent, cannot blindly retry mutating action
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=True,
                candidate_strategies=[RecoveryStrategy.REOBSERVE, RecoveryStrategy.ASK_USER],
                recommended_strategy=RecoveryStrategy.REOBSERVE,
                requires_user=False,
                risk_level=RiskLevel.MEDIUM,
                is_idempotent=False,
                reason=f"Transient {failure_class.value} on non-idempotent tool '{tool_name}'; re-observing state.",
                confidence=0.85,
            )

        # 7. Not Found (Tool or Window)
        if failure_class == FailureClass.NOT_FOUND:
            if tool_name == "system.window_control":
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.RE_RESOLVE_TARGET, RecoveryStrategy.ASK_USER],
                    recommended_strategy=RecoveryStrategy.RE_RESOLVE_TARGET,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=is_idempotent,
                    reason="Window target not found; attempting re-resolution.",
                    confidence=0.85,
                )
            return DiagnosisResult(
                failure_class=failure_class,
                is_recoverable=True,
                candidate_strategies=[RecoveryStrategy.ALTERNATIVE, RecoveryStrategy.ABORT],
                recommended_strategy=RecoveryStrategy.ALTERNATIVE,
                requires_user=False,
                risk_level=RiskLevel.LOW,
                is_idempotent=is_idempotent,
                reason=f"Target or tool '{tool_name}' not found; evaluating alternative tool.",
                confidence=0.8,
            )

        # 8. Post-condition Verification Failed
        if failure_class == FailureClass.VERIFICATION_FAILED:
            if tool_name == "system.window_control":
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.REOBSERVE, RecoveryStrategy.RE_RESOLVE_TARGET],
                    recommended_strategy=RecoveryStrategy.REOBSERVE,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=is_idempotent,
                    reason="Window verification failed; checking for animation/convergence latency.",
                    confidence=0.85,
                )
            if is_idempotent:
                return DiagnosisResult(
                    failure_class=failure_class,
                    is_recoverable=True,
                    candidate_strategies=[RecoveryStrategy.REOBSERVE, RecoveryStrategy.BOUNDED_RETRY],
                    recommended_strategy=RecoveryStrategy.REOBSERVE,
                    requires_user=False,
                    risk_level=RiskLevel.LOW,
                    is_idempotent=True,
                    reason="Post-condition verification failed on idempotent action; re-observing state.",
                    confidence=0.85,
                )

        # 9. Fallback / Unknown: If idempotent, allow bounded attempt; otherwise safe abort
        if is_idempotent:
            return DiagnosisResult(
                failure_class=FailureClass.UNKNOWN,
                is_recoverable=True,
                candidate_strategies=[RecoveryStrategy.BOUNDED_RETRY],
                recommended_strategy=RecoveryStrategy.BOUNDED_RETRY,
                requires_user=False,
                risk_level=RiskLevel.LOW,
                is_idempotent=True,
                reason="Unclassified failure on idempotent tool; single bounded retry permitted.",
                confidence=0.6,
            )

        return DiagnosisResult(
            failure_class=FailureClass.UNKNOWN,
            is_recoverable=False,
            candidate_strategies=[RecoveryStrategy.ABORT],
            recommended_strategy=RecoveryStrategy.ABORT,
            requires_user=False,
            risk_level=RiskLevel.LOW,
            is_idempotent=False,
            reason="Unclassified failure; aborting safely without blind retries.",
            confidence=0.5,
        )
