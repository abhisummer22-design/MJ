"""In-memory recovery attempt and audit tracking (Phase 2.14)."""

from mj.recovery.models import RecoveryAttempt, RecoveryStrategy


class RecoveryHistory:
    """Maintains audit history of recovery attempts, failure fingerprints, and strategy sequences."""

    def __init__(self) -> None:
        self._attempts: dict[str, list[RecoveryAttempt]] = {}
        self._fingerprints: dict[str, list[str]] = {}
        self._strategies: dict[str, list[str]] = {}

    def record_attempt(self, attempt: RecoveryAttempt) -> None:
        """Record an executed recovery attempt."""
        if attempt.recovery_id not in self._attempts:
            self._attempts[attempt.recovery_id] = []
        self._attempts[attempt.recovery_id].append(attempt)

        strat_val = attempt.strategy.value if isinstance(attempt.strategy, RecoveryStrategy) else str(attempt.strategy)
        if attempt.recovery_id not in self._strategies:
            self._strategies[attempt.recovery_id] = []
        self._strategies[attempt.recovery_id].append(strat_val)

    def record_fingerprint(self, recovery_id: str, fingerprint: str) -> None:
        """Record a failure fingerprint."""
        if recovery_id not in self._fingerprints:
            self._fingerprints[recovery_id] = []
        self._fingerprints[recovery_id].append(fingerprint)

    def get_attempts(self, recovery_id: str) -> list[RecoveryAttempt]:
        """Retrieve chronological attempts for a recovery process."""
        return list(self._attempts.get(recovery_id, []))

    def get_fingerprints(self, recovery_id: str) -> list[str]:
        """Retrieve failure fingerprints for a recovery process."""
        return list(self._fingerprints.get(recovery_id, []))

    def get_strategy_history(self, recovery_id: str) -> list[str]:
        """Retrieve chronological list of executed recovery strategy names."""
        return list(self._strategies.get(recovery_id, []))
