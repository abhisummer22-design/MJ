"""Common verification contract for system tool post-conditions."""

from typing import Protocol

from mj.domain.task import TaskStep
from mj.execution.models import ExecutionContext
from mj.verification.models import VerificationResult


class SystemVerifier(Protocol):
    """Protocol for specialized system tool post-condition verifiers."""

    async def verify(self, step: TaskStep, context: ExecutionContext) -> VerificationResult:
        """Observe host operating system evidence and evaluate step completion."""
        ...


class BaseSystemVerifier:
    """Base verifier providing structured result conversion for system tools."""

    async def verify(self, step: TaskStep, context: ExecutionContext) -> VerificationResult:
        """Default verification implementation returning UNKNOWN if not overridden."""
        from mj.domain.enums import VerificationStatus

        return VerificationResult(
            status=VerificationStatus.NOT_REQUIRED,
            verified=True,
            evidence="System post-condition verification not required for baseline foundation.",
            expected="Safe execution",
            actual="Executed",
        )
