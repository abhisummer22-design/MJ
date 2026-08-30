"""Recovery policy table and deterministic strategy resolution (Phase 2.14)."""

from mj.recovery.models import FailureClass, RecoveryDecision, RecoveryStrategy


class RecoveryPolicyTable:
    """Configurable deterministic policy table governing recovery strategies."""

    def __init__(
        self,
        max_attempts: int = 3,
        base_backoff_seconds: float = 0.2,
        max_backoff_seconds: float = 4.0,
        known_alternatives: dict[str, str] | None = None,
    ) -> None:
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.known_alternatives = known_alternatives or {
            "browser.chrome": "browser.edge",
            "system.open_app_chrome": "system.open_app_edge",
        }

    def compute_backoff(self, attempt_number: int) -> float:
        """Calculate bounded exponential backoff delay."""
        delay = self.base_backoff_seconds * (2 ** max(0, attempt_number - 1))
        return min(delay, self.max_backoff_seconds)

    def evaluate(
        self,
        failure_class: FailureClass,
        attempt_number: int,
        tool_name: str,
        alternative_tool: str | None = None,
    ) -> RecoveryDecision:
        """Evaluate failure conditions against policy rules to produce a RecoveryDecision."""
        # 1. Hard retry limit enforcement
        if attempt_number >= self.max_attempts:
            return RecoveryDecision(
                strategy=RecoveryStrategy.ABORT,
                abort=True,
                reason=f"Maximum recovery attempts limit ({self.max_attempts}) reached.",
            )

        # 2. State Not Ready / Verification Delay / Re-observation
        if failure_class in {FailureClass.STATE_NOT_READY, FailureClass.VERIFICATION_NOT_CONVERGED}:
            backoff = self.compute_backoff(attempt_number)
            return RecoveryDecision(
                strategy=RecoveryStrategy.REOBSERVE,
                retry_allowed=True,
                backoff_seconds=backoff,
                reason=f"State delay detected ({failure_class.value}); performing re-observation with {backoff:.2f}s delay.",
            )

        # 3. Stale State / Stale Target
        if failure_class == FailureClass.STALE_STATE:
            if tool_name == "system.window_control":
                return RecoveryDecision(
                    strategy=RecoveryStrategy.RE_RESOLVE_TARGET,
                    retry_allowed=True,
                    reason="Window target or handle is stale; attempting target re-resolution.",
                )
            if tool_name in {"system.system_overview", "system.process_monitor"}:
                return RecoveryDecision(
                    strategy=RecoveryStrategy.REFRESH_STATE,
                    retry_allowed=True,
                    reason="System telemetry snapshot is stale; refreshing state.",
                )

        # 4. Transient / Timeout / Network: Bounded Retry
        if failure_class in {FailureClass.TIMEOUT, FailureClass.NETWORK, FailureClass.TRANSIENT, FailureClass.RESOURCE_CONTENTION}:
            backoff = self.compute_backoff(attempt_number)
            return RecoveryDecision(
                strategy=RecoveryStrategy.RETRY,
                retry_allowed=True,
                backoff_seconds=backoff,
                reason=f"Transient {failure_class.value} error; bounded retry permitted with {backoff:.2f}s backoff.",
            )

        # 5. Not Found: Alternative Tool Evaluation
        if failure_class == FailureClass.NOT_FOUND:
            alt = alternative_tool or self.known_alternatives.get(tool_name)
            if alt:
                return RecoveryDecision(
                    strategy=RecoveryStrategy.ALTERNATIVE,
                    alternative_tool=alt,
                    reason=f"Tool '{tool_name}' not available; selecting registered alternative '{alt}'.",
                )
            if tool_name == "system.window_control":
                return RecoveryDecision(
                    strategy=RecoveryStrategy.RE_RESOLVE_TARGET,
                    retry_allowed=True,
                    reason="Window target not found; attempting re-resolution.",
                )
            return RecoveryDecision(
                strategy=RecoveryStrategy.ABORT,
                abort=True,
                reason=f"Tool '{tool_name}' not found and no alternative is registered.",
            )

        # 6. Verification Failed: Post-Condition Re-Observation / Retry
        if failure_class == FailureClass.VERIFICATION_FAILED:
            backoff = self.compute_backoff(attempt_number)
            return RecoveryDecision(
                strategy=RecoveryStrategy.RETRY,
                retry_allowed=True,
                backoff_seconds=backoff,
                reason="Post-condition verification failed; attempting bounded re-execution or re-observation.",
            )

        # 7. Destructive Operation / File Operation Failure
        if failure_class == FailureClass.DESTRUCTIVE_OPERATION_FAILURE or tool_name == "system.file_operations":
            return RecoveryDecision(
                strategy=RecoveryStrategy.FILE_INSPECTION,
                retry_allowed=False,
                reason="Filesystem operation state uncertain; inspecting actual filesystem state.",
            )

        # 8. User Ambiguity, Invalid Arguments, Authentication: Ask User
        if failure_class in {
            FailureClass.INVALID_INPUT,
            FailureClass.INVALID_ARGUMENT,
            FailureClass.AUTHENTICATION,
            FailureClass.USER_AMBIGUITY,
        }:
            return RecoveryDecision(
                strategy=RecoveryStrategy.ASK_USER,
                ask_user=True,
                user_prompt=f"Action encountered {failure_class.value}. User clarification or intervention required.",
                reason=f"Cannot self-heal {failure_class.value} without user input.",
            )

        # 9. Permission Denied / Security: Strictly Abort / Cannot Self-Bypass
        if failure_class in {FailureClass.PERMISSION, FailureClass.PERMISSION_FAILURE, FailureClass.SECURITY_FAILURE, FailureClass.POLICY_DENIED}:
            return RecoveryDecision(
                strategy=RecoveryStrategy.ABORT,
                abort=True,
                reason="Permission denied by security policy. Self-healing cannot bypass authorization.",
            )

        # 10. User Cancelled
        if failure_class == FailureClass.USER_CANCELLED:
            return RecoveryDecision(
                strategy=RecoveryStrategy.ABORT,
                abort=True,
                reason="Operation cancelled by user.",
            )

        # 11. Default Safe Fallback
        return RecoveryDecision(
            strategy=RecoveryStrategy.ABORT,
            abort=True,
            reason=f"Unclassified failure '{failure_class.value}'; aborting safely.",
        )
