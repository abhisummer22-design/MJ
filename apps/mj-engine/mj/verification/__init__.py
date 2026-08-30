"""Observation, Verification & Result Evaluation Module (Phase 1 / Step 1.13)."""

from mj.verification.engine import VerificationEngine
from mj.verification.errors import (
    ObservationError,
    StrategyNotFoundError,
    VerificationError,
    VerificationTimeoutError,
)
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import (
    EvaluatedResult,
    EvaluationOutcome,
    Observation,
    ObservationSource,
    VerificationQuality,
    VerificationResult,
)
from mj.verification.observer import SystemObserver, sanitize_evidence_payload
from mj.verification.registry import (
    VerificationRegistry,
    get_default_verification_registry,
)
from mj.verification.strategies import (
    BaseVerificationStrategy,
    FilesystemVerificationStrategy,
    NoVerificationStrategy,
    ProcessVerificationStrategy,
    StructureValidationStrategy,
    WebSearchVerificationStrategy,
)

__all__ = [
    "BaseVerificationStrategy",
    "EvaluatedResult",
    "EvaluationOutcome",
    "FilesystemVerificationStrategy",
    "NoVerificationStrategy",
    "Observation",
    "ObservationError",
    "ObservationSource",
    "ProcessVerificationStrategy",
    "ResultEvaluator",
    "StrategyNotFoundError",
    "StructureValidationStrategy",
    "SystemObserver",
    "VerificationEngine",
    "VerificationError",
    "VerificationQuality",
    "VerificationRegistry",
    "VerificationResult",
    "VerificationTimeoutError",
    "WebSearchVerificationStrategy",
    "get_default_verification_registry",
    "sanitize_evidence_payload",
]
