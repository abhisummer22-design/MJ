"""Post-operation observation and verification engine for display brightness."""

from mj.domain.enums import VerificationStatus
from mj.tools.system.display.models import BrightnessAction, BrightnessState
from mj.verification.models import VerificationResult


class BrightnessStateVerifier:
    """Verifies that observed post-operation brightness state matches expected parameters."""

    DEFAULT_TOLERANCE_PCT: int = 2

    def verify_action(
        self,
        action: BrightnessAction | str,
        observed_state: BrightnessState,
        requested_value: float | None = None,
        previous_state: BrightnessState | None = None,
    ) -> VerificationResult:
        """Compare requested brightness action against observed resulting state."""
        if hasattr(action, "value"):
            act_str = action.value
        else:
            act_str = str(action).lower().strip()

        # Handle unsupported hardware cleanly
        if not observed_state.supported:
            if act_str == BrightnessAction.GET.value:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence="Display brightness query verified as unsupported on this hardware.",
                    expected="Hardware support status",
                    actual="Supported = False",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Cannot verify brightness mutation: display hardware does not support brightness control.",
                expected="Hardware brightness support",
                actual="Supported = False",
                error="Brightness control not supported on this display",
            )

        # 1. Action: GET
        if act_str == BrightnessAction.GET.value:
            if observed_state.brightness is not None and 0 <= observed_state.brightness <= 100:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Display brightness read as {observed_state.brightness}%.",
                    expected="Valid brightness level [0 - 100]",
                    actual=f"Brightness {observed_state.brightness}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Observed brightness {observed_state.brightness} is outside valid range [0 - 100].",
                expected="Brightness between 0 and 100",
                actual=f"{observed_state.brightness}%",
                error="Invalid brightness percentage observed",
            )

        # 2. Action: SET
        if act_str == BrightnessAction.SET.value:
            if requested_value is None:
                return VerificationResult(
                    status=VerificationStatus.FAILED,
                    verified=True,
                    evidence="No target brightness was specified for set verification.",
                    expected="Numeric target brightness",
                    actual="None",
                    error="Missing requested target value",
                )
            if observed_state.brightness is None:
                return VerificationResult(
                    status=VerificationStatus.FAILED,
                    verified=True,
                    evidence="Observed brightness is None.",
                    expected=f"Brightness ~ {requested_value}%",
                    actual="None",
                    error="Missing observed brightness",
                )
            target = round(requested_value)
            diff = abs(observed_state.brightness - target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Display brightness verified at {observed_state.brightness}% (target: {target}%).",
                    expected=f"Brightness ~ {target}%",
                    actual=f"{observed_state.brightness}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Brightness mismatch: expected ~{target}%, observed {observed_state.brightness}% (diff: {diff}%).",
                expected=f"{target}%",
                actual=f"{observed_state.brightness}%",
                error=f"Brightness set verification failed (diff: {diff}%)",
            )

        # 3. Action: INCREASE
        if act_str == BrightnessAction.INCREASE.value:
            delta = float(requested_value) if requested_value is not None else 10.0
            prev_b = previous_state.brightness if (previous_state and previous_state.brightness is not None) else (observed_state.brightness or 50)
            expected_target = min(100, round(prev_b + delta))
            cur_b = observed_state.brightness if observed_state.brightness is not None else 0
            diff = abs(cur_b - expected_target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Brightness increased from {prev_b}% to {observed_state.brightness}% (target: {expected_target}%).",
                    expected=f"Brightness ~ {expected_target}%",
                    actual=f"{observed_state.brightness}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Brightness increase mismatch: expected {expected_target}%, observed {observed_state.brightness}%.",
                expected=f"{expected_target}%",
                actual=f"{observed_state.brightness}%",
                error="Brightness increase verification failed",
            )

        # 4. Action: DECREASE
        if act_str == BrightnessAction.DECREASE.value:
            delta = float(requested_value) if requested_value is not None else 10.0
            prev_b = previous_state.brightness if (previous_state and previous_state.brightness is not None) else (observed_state.brightness or 50)
            expected_target = max(0, round(prev_b - delta))
            cur_b = observed_state.brightness if observed_state.brightness is not None else 0
            diff = abs(cur_b - expected_target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Brightness decreased from {prev_b}% to {observed_state.brightness}% (target: {expected_target}%).",
                    expected=f"Brightness ~ {expected_target}%",
                    actual=f"{observed_state.brightness}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Brightness decrease mismatch: expected {expected_target}%, observed {observed_state.brightness}%.",
                expected=f"{expected_target}%",
                actual=f"{observed_state.brightness}%",
                error="Brightness decrease verification failed",
            )

        return VerificationResult(
            status=VerificationStatus.UNKNOWN,
            verified=False,
            evidence=f"Unrecognized action '{action}' during brightness verification.",
            expected="Known brightness action",
            actual=str(action),
        )
