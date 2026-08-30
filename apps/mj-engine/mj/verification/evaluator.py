"""ResultEvaluator normalizing step and task verification outcomes."""

from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolResult
from mj.verification.models import EvaluatedResult, EvaluationOutcome, VerificationResult


class ResultEvaluator:
    """Evaluates raw execution outcomes against verification evidence to produce normalized results."""

    def evaluate(
        self,
        tool_result: ToolResult,
        verification: VerificationResult,
    ) -> EvaluatedResult:
        """Combine raw execution result and post-condition verification into an EvaluatedResult."""
        # 1. Execution Failure
        if not tool_result.success:
            error_msg = tool_result.error.message if tool_result.error else "Execution failed"
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=True,
                summary=f"Tool '{tool_result.tool_name}' failed execution: {error_msg}",
                evidence=verification.evidence,
                retryable=tool_result.retryable,
                user_action_required=False,
                verification=verification,
            )

        # 2. Verified Success or Not Required
        if verification.status in {VerificationStatus.VERIFIED, VerificationStatus.NOT_REQUIRED}:
            is_verified = verification.status == VerificationStatus.VERIFIED
            return EvaluatedResult(
                outcome=EvaluationOutcome.SUCCESS,
                verified=is_verified,
                summary=f"Action '{tool_result.tool_name}' completed and verified successfully.",
                evidence=verification.evidence,
                retryable=False,
                user_action_required=False,
                verification=verification,
            )

        if verification.status == VerificationStatus.UNSUPPORTED:
            return EvaluatedResult(
                outcome=EvaluationOutcome.SUCCESS,
                verified=False,
                summary=f"Action '{tool_result.tool_name}' completed, verification unsupported.",
                evidence=verification.evidence,
                retryable=False,
                user_action_required=False,
                verification=verification,
            )

        if verification.status == VerificationStatus.PARTIAL:
            return EvaluatedResult(
                outcome=EvaluationOutcome.PARTIAL_SUCCESS,
                verified=True,
                summary=f"Action '{tool_result.tool_name}' partially verified.",
                evidence=verification.evidence,
                retryable=False,
                user_action_required=True,
                verification=verification,
            )

        if verification.status == VerificationStatus.TIMEOUT:
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=False,
                summary=f"Action '{tool_result.tool_name}' verification timed out.",
                evidence=verification.evidence,
                retryable=True,
                user_action_required=True,
                verification=verification,
            )

        if verification.status == VerificationStatus.CANCELLED:
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=False,
                summary=f"Action '{tool_result.tool_name}' verification cancelled.",
                evidence=verification.evidence,
                retryable=False,
                user_action_required=True,
                verification=verification,
            )

        if verification.status == VerificationStatus.STALE:
            return EvaluatedResult(
                outcome=EvaluationOutcome.UNKNOWN,
                verified=False,
                summary=f"Action '{tool_result.tool_name}' verification stale.",
                evidence=verification.evidence,
                retryable=True,
                user_action_required=True,
                verification=verification,
            )

        # 3. Disproved Outcome (Tool claimed success, but observation proved failure)
        if verification.status == VerificationStatus.FAILED:
            error_detail = verification.error or verification.evidence
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=True,
                summary=f"Tool '{tool_result.tool_name}' claimed success, but verification failed: {error_detail}",
                evidence=verification.evidence,
                retryable=True,
                user_action_required=True,
                verification=verification,
            )

        # 4. Inconclusive / Unknown Outcome
        return EvaluatedResult(
            outcome=EvaluationOutcome.UNKNOWN,
            verified=False,
            summary=f"Action '{tool_result.tool_name}' executed, but post-condition outcome could not be verified.",
            evidence=verification.evidence,
            retryable=False,
            user_action_required=True,
            verification=verification,
        )

    def aggregate_step_evaluations(
        self,
        evaluations: list[EvaluatedResult],
    ) -> EvaluatedResult:
        """Aggregate a sequence of step-level evaluations into a unified task outcome."""
        if not evaluations:
            return EvaluatedResult(
                outcome=EvaluationOutcome.UNKNOWN,
                verified=False,
                summary="No step evaluations provided.",
            )

        total = len(evaluations)
        successes = sum(1 for e in evaluations if e.outcome == EvaluationOutcome.SUCCESS)
        failures = sum(1 for e in evaluations if e.outcome == EvaluationOutcome.FAILED)
        unknowns = sum(1 for e in evaluations if e.outcome == EvaluationOutcome.UNKNOWN)

        all_evidence = " | ".join(e.evidence for e in evaluations if e.evidence)

        if successes == total:
            return EvaluatedResult(
                outcome=EvaluationOutcome.SUCCESS,
                verified=all(e.verified for e in evaluations),
                summary=f"All {total} task steps completed and verified successfully.",
                evidence=all_evidence,
            )

        if failures == total:
            return EvaluatedResult(
                outcome=EvaluationOutcome.FAILED,
                verified=True,
                summary=f"All {total} task steps failed verification.",
                evidence=all_evidence,
                user_action_required=True,
            )

        # Partial success or mixed outcome
        return EvaluatedResult(
            outcome=EvaluationOutcome.PARTIAL_SUCCESS,
            verified=False,
            summary=f"Task partially completed: {successes}/{total} steps succeeded ({failures} failed, {unknowns} unverified).",
            evidence=all_evidence,
            user_action_required=True,
        )
