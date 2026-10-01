"""Recovery safety guards, circuit breakers, and loop detectors (Phase 2.14)."""

from typing import Any

from mj.recovery.models import DiagnosisResult, RecoveryDecision, RecoveryStrategy
from mj.tools.registry import ToolRegistry, get_default_tool_registry


class CircuitBreaker:
    """Tracks consecutive failures and trips to prevent excessive repeated recovery attempts."""

    def __init__(self, failure_threshold: int = 3, max_total_attempts: int = 5) -> None:
        self.failure_threshold = failure_threshold
        self.max_total_attempts = max_total_attempts
        self._failure_counts: dict[str, int] = {}
        self._total_attempts: dict[str, int] = {}

    def record_attempt(self, key: str) -> None:
        """Increment total attempt count for a recovery process."""
        self._total_attempts[key] = self._total_attempts.get(key, 0) + 1

    def record_failure(self, fingerprint: str) -> int:
        """Record consecutive failure for a fingerprint and return current count."""
        count = self._failure_counts.get(fingerprint, 0) + 1
        self._failure_counts[fingerprint] = count
        return count

    def reset(self, fingerprint: str | None = None, key: str | None = None) -> None:
        """Reset failure counts upon successful recovery."""
        if fingerprint and fingerprint in self._failure_counts:
            self._failure_counts[fingerprint] = 0
        if key and key in self._total_attempts:
            self._total_attempts[key] = 0

    def is_tripped(self, fingerprint: str, key: str | None = None) -> tuple[bool, str]:
        """Check if circuit breaker is tripped due to repeated failures or total budget exhaustion."""
        count = self._failure_counts.get(fingerprint, 0)
        if count >= self.failure_threshold:
            return True, f"Circuit breaker tripped: {count} consecutive failures for '{fingerprint}'."

        if key:
            tot = self._total_attempts.get(key, 0)
            if tot >= self.max_total_attempts:
                return True, f"Circuit breaker tripped: total recovery attempt budget ({self.max_total_attempts}) exhausted."

        return False, "Circuit closed (healthy)."


class LoopDetector:
    """Detects alternating cycles in recovery strategies to prevent oscillation loops."""

    def is_looping(self, strategy_history: list[str | RecoveryStrategy]) -> tuple[bool, str]:
        """Detect 2-cycle or 3-cycle oscillations in recovery strategy history."""
        hist = [s.value if isinstance(s, RecoveryStrategy) else str(s) for s in strategy_history]
        n = len(hist)

        # Need at least 4 attempts to detect a 2-cycle (A -> B -> A -> B)
        if n >= 4 and hist[-1] == hist[-3] and hist[-2] == hist[-4] and hist[-1] != hist[-2]:
            return True, f"Recovery oscillation loop detected: alternating between '{hist[-2]}' and '{hist[-1]}'."

        # Detect 3-cycle (A -> B -> C -> A -> B -> C)
        if n >= 6 and hist[-1] == hist[-4] and hist[-2] == hist[-5] and hist[-3] == hist[-6]:
            return True, f"Recovery oscillation loop detected: 3-step cycle '{hist[-3]} -> {hist[-2]} -> {hist[-1]}'."

        return False, "No strategy loop detected."


class RecoveryGuard:
    """Enforces safety invariants before authorizing any self-healing recovery action."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        loop_detector: LoopDetector | None = None,
    ) -> None:
        self.registry = registry or get_default_tool_registry()
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self.loop_detector = loop_detector or LoopDetector()

    def validate_plan(
        self,
        decision: RecoveryDecision | DiagnosisResult,
        attempt_number: int,
        max_attempts: int,
        recent_fingerprints: list[str],
        current_fingerprint: str,
        strategy_history: list[str | RecoveryStrategy] | None = None,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        context: Any | None = None,
    ) -> tuple[bool, str]:
        """Verify that the proposed recovery decision conforms to strict safety rules."""
        strategy = decision.strategy if hasattr(decision, "strategy") else getattr(decision, "recommended_strategy", RecoveryStrategy.ABORT)
        strat_val = strategy.value if isinstance(strategy, RecoveryStrategy) else str(strategy)

        # 1. Attempt Count Invariant
        if attempt_number > max_attempts:
            return False, f"Attempt {attempt_number} exceeds maximum allowed attempts ({max_attempts})."

        # 2. Circuit Breaker / Consecutive Failure Invariant
        tripped, cb_reason = self.circuit_breaker.is_tripped(current_fingerprint)
        if tripped:
            return False, cb_reason

        # 3. Repeated Failure Invariant (Backwards-compatible check)
        if (
            len(recent_fingerprints) >= 2
            and recent_fingerprints[-1] == current_fingerprint
            and recent_fingerprints[-2] == current_fingerprint
        ):
            return False, f"Identical failure '{current_fingerprint}' repeated multiple times. Aborting."

        # 4. Loop Detection
        if strategy_history:
            is_loop, loop_reason = self.loop_detector.is_looping(strategy_history)
            if is_loop:
                return False, loop_reason

        # 5. Security Invariant: No Permission Bypass
        if strat_val in {RecoveryStrategy.RETRY.value, RecoveryStrategy.BOUNDED_RETRY.value} and (
            "permission" in current_fingerprint.lower()
            or "security" in current_fingerprint.lower()
            or "policy_denied" in current_fingerprint.lower()
        ):
            return False, "Self-healing cannot retry permission-denied or security-blocked actions."

        # 6. Security Invariant: No Shell / PowerShell / CMD / Code Execution
        disallowed_tools = {"powershell", "cmd", "bash", "sh", "exec", "eval", "shell"}
        if strat_val == RecoveryStrategy.ALTERNATIVE.value:
            alt = getattr(decision, "alternative_tool", None)
            # Two different problems, and they used to be reported as one. "Nothing was proposed"
            # and "what was proposed is not registered" call for completely different fixes, so
            # say which it is - reporting both as a registration problem sends you looking in the
            # registry when the real answer is that no alternative was ever chosen.
            if not alt:
                return False, (
                    "The alternative-tool strategy was chosen without naming an alternative tool. "
                    "There is nothing registered to switch to, so recovery cannot continue - and "
                    "the original failure, not this, is what needs looking at."
                )
            if not self.registry.has(alt):
                return False, f"Alternative tool '{alt}' is not registered in ToolRegistry."
            if any(dis in alt.lower() for dis in disallowed_tools):
                return False, f"Execution of dangerous tool '{alt}' is strictly prohibited by security guard."

        # 7. File Operations Invariant: No Blind Delete Auto-Retry
        t_name = tool_name or (current_fingerprint.split(":")[0] if ":" in current_fingerprint else "")
        args = arguments or {}
        if t_name == "system.file_operations":
            op = str(args.get("operation", "")).lower()
            if op == "delete" and strat_val in {RecoveryStrategy.RETRY.value, RecoveryStrategy.BOUNDED_RETRY.value}:
                return False, "Blind auto-retry of delete operations is strictly prohibited; file inspection required."

        # 8. Window Close Safety: Never turn close into process kill
        if t_name == "system.window_control":
            action = str(args.get("action", "")).lower()
            if action == "close" and strat_val in {RecoveryStrategy.RETRY.value, RecoveryStrategy.BOUNDED_RETRY.value}:
                return False, "Blind retry of window close is prohibited; re-observation or user escalation required."

        return True, "Recovery plan validated by guard."
