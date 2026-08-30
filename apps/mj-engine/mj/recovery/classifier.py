"""FailureClassifier categorizing execution, system, and verification errors (Phase 2.14)."""

from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolResult
from mj.recovery.models import FailureClass
from mj.verification.models import VerificationResult


class FailureClassifier:
    """Classifies operational, system, and verification errors into deterministic failure categories."""

    def classify(
        self,
        tool_result: ToolResult | None = None,
        verification: VerificationResult | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> FailureClass:
        """Classify failure using structured error codes, messages, and verification results."""
        # 1. User Cancellation
        code = (error_code or (tool_result.error.code if tool_result and tool_result.error else "")).upper()
        msg = (error_message or (tool_result.error.message if tool_result and tool_result.error else "")).lower()

        if "CANCELLED" in code or "cancel" in msg or (verification and verification.status == VerificationStatus.CANCELLED):
            return FailureClass.USER_CANCELLED

        # 2. Verification-specific failure & Stale/Timeout in verification
        if verification:
            if verification.status == VerificationStatus.STALE:
                return FailureClass.STALE_STATE
            if verification.status == VerificationStatus.TIMEOUT:
                return FailureClass.TIMEOUT
            if verification.status == VerificationStatus.FAILED:
                # If evidence indicates state was simply not ready or converged
                if "converge" in (verification.error or "").lower() or "not yet" in (verification.error or "").lower():
                    return FailureClass.VERIFICATION_NOT_CONVERGED
                return FailureClass.VERIFICATION_FAILED

        # 3. Timeout Classification
        if "TIMEOUT" in code or "timed out" in msg or "timeout" in msg:
            return FailureClass.TIMEOUT

        # 4. Permission / Security / Policy Classification
        if (
            "PERMISSION" in code
            or "POLICY_DENIED" in code
            or "SECURITY" in code
            or "unauthorized" in msg
            or "permission denied" in msg
            or "security" in msg
            or "access denied" in msg
        ):
            return FailureClass.PERMISSION

        # 5. Invalid Arguments / Validation Classification
        if (
            "ARGUMENT" in code
            or "INVALID" in code
            or "invalid argument" in msg
            or "validation failed" in msg
            or "character" in msg
            or "traversal" in msg
            or "schema error" in msg
        ):
            return FailureClass.INVALID_ARGUMENT

        # 6. Not Found / Missing Tool or Target Classification
        if (
            "NOT_FOUND" in code
            or "not registered" in msg
            or "cannot find" in msg
            or "not found" in msg
            or "does not exist" in msg
            or "no such file" in msg
        ):
            return FailureClass.NOT_FOUND

        # 7. Authentication Classification
        if "AUTH" in code or "401" in code or "403" in code or "credentials" in msg or "token expired" in msg:
            return FailureClass.AUTHENTICATION

        # 8. Stale State / Handle Stale Classification
        if "STALE" in code or "stale" in msg or "invalid handle" in msg or "closed" in msg or ("hwnd" in msg and "not valid" in msg):
            return FailureClass.STALE_STATE

        # 9. State Not Ready / Convergence Delay
        if "NOT_READY" in code or "convergence" in msg or "not ready" in msg or "animating" in msg:
            return FailureClass.STATE_NOT_READY

        # 10. Resource Contention / File Lock / Busy
        if "BUSY" in code or "LOCKED" in code or "in use" in msg or "sharing violation" in msg or "busy" in msg:
            return FailureClass.RESOURCE_CONTENTION

        # 11. Provider / Driver Failure
        if "PROVIDER" in code or "dxva2" in msg or "coreaudio" in msg or "wmi" in msg or "driver" in msg:
            return FailureClass.PROVIDER_FAILURE

        # 12. Network Classification
        if "NETWORK" in code or "connection" in msg or "disconnected" in msg or "socket" in msg or "reset" in msg:
            return FailureClass.NETWORK

        # 13. User Ambiguity
        if "AMBIGU" in code or "ambigu" in msg or "multiple matches" in msg:
            return FailureClass.USER_AMBIGUITY

        # 14. Destructive Operation Failure
        if "FILE_OPERATION" in code or "overwrite" in msg or "delete" in msg:
            return FailureClass.DESTRUCTIVE_OPERATION_FAILURE

        # 15. Transient Execution Failures
        if "TRANSIENT" in code or "temporary" in msg or "retryable" in msg:
            return FailureClass.TRANSIENT

        return FailureClass.UNKNOWN

    def compute_failure_fingerprint(
        self,
        tool_name: str,
        failure_class: FailureClass,
        error_code: str | None = None,
    ) -> str:
        """Generate stable, secret-free fingerprint to detect repeated identical failures."""
        code_str = (error_code or "NONE").upper()
        return f"{tool_name}:{failure_class.value}:{code_str}"
