"""Core VerificationEngine coordinating evidence observation, strategy verification, and evaluation."""

import asyncio
import logging
import time

from mj.domain.common import utc_now
from mj.domain.enums import TaskStepStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.execution.events import emit_execution_event
from mj.verification.errors import VerificationTimeoutError
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluatedResult, EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver
from mj.verification.registry import VerificationRegistry, get_default_verification_registry

logger = logging.getLogger("mj.verification.engine")


class VerificationEngine:
    """Independent verification engine ensuring post-condition validity before task completion."""

    def __init__(
        self,
        registry: VerificationRegistry | None = None,
        observer: SystemObserver | None = None,
        evaluator: ResultEvaluator | None = None,
    ) -> None:
        self.registry = registry or get_default_verification_registry()
        self.observer = observer or SystemObserver()
        self.evaluator = evaluator or ResultEvaluator()

    async def verify_step(
        self,
        step: TaskStep,
        timeout_seconds: float = 5.0,
        cancelled: asyncio.Event | None = None,
    ) -> EvaluatedResult:
        """Verify the post-conditions of an executed TaskStep.

        Args:
            step: TaskStep with completed tool_call and tool_result.
            timeout_seconds: Maximum duration for observation polling.
            cancelled: Optional event to cancel verification early.

        Returns:
            EvaluatedResult containing normalized outcome, verification result, and evidence.
        """
        start_time = time.perf_counter()
        tool_call = step.tool_call
        tool_result = step.tool_result

        def create_failed_verif(status: VerificationStatus, message: str, error: str | None = None) -> EvaluatedResult:
            verif = VerificationResult(
                status=status,
                verified=False,
                evidence=message,
                expected="Valid execution result",
                actual="Verification aborted",
                error=error or message,
                duration_ms=(time.perf_counter() - start_time) * 1000.0,
            )
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=False,
                summary=message,
                verification=verif,
            )

        if tool_call is None or tool_result is None:
            return create_failed_verif(
                VerificationStatus.FAILED,
                "Cannot verify step: missing tool_call or tool_result.",
                "Step lacks tool_call or tool_result"
            )

        # Check stale observation
        if tool_result.completed_at:
            age = (utc_now() - tool_result.completed_at).total_seconds()
            if age > 30.0:
                verif = VerificationResult(
                    status=VerificationStatus.STALE,
                    verified=False,
                    evidence=f"Observation is stale (age: {age:.1f}s)",
                    expected="Recent execution result",
                    actual="Stale data",
                    error="Result older than 30s",
                    duration_ms=(time.perf_counter() - start_time) * 1000.0,
                )

                return EvaluatedResult(
                    outcome=EvaluationOutcome.UNKNOWN,
                    verified=False,
                    summary="Step could not be verified because result is stale.",
                    verification=verif,
                )

        if cancelled and cancelled.is_set():
            return create_failed_verif(VerificationStatus.CANCELLED, "Verification cancelled before starting.")

        # 1. Emit Progress Event: Verification Started
        await emit_execution_event(
            {
                "type": "VERIFICATION_STARTED",
                "task_id": step.task_id,
                "step_id": step.step_id,
                "tool_name": tool_call.tool_name,
            }
        )

        # 2. Select Strategy
        strategy = self.registry.get_strategy_for_tool(tool_call.tool_name)

        # 3. Perform Observation & Strategy Verification
        try:
            verif_result = await strategy.verify(
                tool_call=tool_call,
                tool_result=tool_result,
                observer=self.observer,
                timeout_seconds=timeout_seconds,
            )
        except VerificationTimeoutError as err:
            logger.warning(f"Verification timeout for '{tool_call.tool_name}': {err}")
            verif_result = VerificationResult(
                status=VerificationStatus.TIMEOUT,
                verified=False,
                evidence=f"Verification timed out: {err}",
                expected="Successful verification execution",
                actual="Timeout occurred",
                error=str(err),
            )
        except asyncio.CancelledError as err:
            logger.warning(f"Verification cancelled for '{tool_call.tool_name}'")
            verif_result = VerificationResult(
                status=VerificationStatus.CANCELLED,
                verified=False,
                evidence="Verification was cancelled during execution.",
                expected="Successful verification execution",
                actual="Cancelled",
                error=str(err),
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(f"Error during strategy verification for '{tool_call.tool_name}': {err}")
            verif_result = VerificationResult(
                status=VerificationStatus.UNKNOWN,
                verified=False,
                evidence=f"Verification strategy encountered an error: {err}",
                expected="Successful verification execution",
                actual="Exception occurred",
                error=str(err),
            )

        if cancelled and cancelled.is_set() and verif_result.status != VerificationStatus.CANCELLED:
            verif_result = VerificationResult(
                status=VerificationStatus.CANCELLED,
                verified=False,
                evidence="Verification was cancelled after execution.",
                expected="Successful verification execution",
                actual="Cancelled",
                error="Cancelled",
            )

        verif_result.duration_ms = (time.perf_counter() - start_time) * 1000.0
        verif_result.strategy_name = strategy.__class__.__name__

        # 4. Update ToolResult & TaskStep States
        tool_result.verification_status = verif_result.status
        if verif_result.status in {VerificationStatus.VERIFIED, VerificationStatus.NOT_REQUIRED}:
            step.status = TaskStepStatus.COMPLETED
        elif verif_result.status == VerificationStatus.FAILED:
            step.status = TaskStepStatus.FAILED

        # 5. Evaluate Final Normalized Result
        evaluated = self.evaluator.evaluate(
            tool_result=tool_result,
            verification=verif_result,
        )

        # 6. Emit Progress Event: Verification Completed
        await emit_execution_event(
            {
                "type": "VERIFICATION_RESULT",
                "task_id": step.task_id,
                "step_id": step.step_id,
                "tool_name": tool_call.tool_name,
                "status": verif_result.status.value,
                "outcome": evaluated.outcome.value,
                "summary": evaluated.summary,
                "evidence": evaluated.evidence,
            }
        )

        return evaluated
