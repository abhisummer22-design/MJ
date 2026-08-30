"""Self-Healing & Failure Recovery Module (Phase 2.14)."""

from mj.recovery.classifier import FailureClassifier
from mj.recovery.diagnosis import DiagnosisEngine
from mj.recovery.engine import RecoveryEngine, SelfHealingEngine
from mj.recovery.events import emit_recovery_event
from mj.recovery.guards import CircuitBreaker, LoopDetector, RecoveryGuard
from mj.recovery.history import RecoveryHistory
from mj.recovery.models import (
    DiagnosisResult,
    FailureCategory,
    FailureClass,
    RecoveryAttempt,
    RecoveryDecision,
    RecoveryPlan,
    RecoveryResult,
    RecoveryStatus,
    RecoveryStrategy,
)
from mj.recovery.policies import RecoveryPolicyTable
from mj.recovery.strategies import (
    AlternativeToolRecoveryStrategy,
    BaseRecoveryStrategy,
    BoundedRetryRecoveryStrategy,
    FileInspectionRecoveryStrategy,
    RecoveryContext,
    RecoveryStrategyRegistry,
    ReobserveRecoveryStrategy,
    ReResolveTargetRecoveryStrategy,
    RefreshStateRecoveryStrategy,
    get_default_recovery_strategy_registry,
)

__all__ = [
    "AlternativeToolRecoveryStrategy",
    "BaseRecoveryStrategy",
    "BoundedRetryRecoveryStrategy",
    "CircuitBreaker",
    "DiagnosisEngine",
    "DiagnosisResult",
    "FailureCategory",
    "FailureClass",
    "FailureClassifier",
    "FileInspectionRecoveryStrategy",
    "LoopDetector",
    "ReResolveTargetRecoveryStrategy",
    "RecoveryAttempt",
    "RecoveryContext",
    "RecoveryDecision",
    "RecoveryEngine",
    "RecoveryGuard",
    "RecoveryHistory",
    "RecoveryPlan",
    "RecoveryPolicyTable",
    "RecoveryResult",
    "RecoveryStatus",
    "RecoveryStrategy",
    "RecoveryStrategyRegistry",
    "RefreshStateRecoveryStrategy",
    "ReobserveRecoveryStrategy",
    "SelfHealingEngine",
    "emit_recovery_event",
    "get_default_recovery_strategy_registry",
]
