"""Post-operation observation and verification engine for volume state."""


from mj.domain.enums import VerificationStatus
from mj.tools.system.audio.models import VolumeAction, VolumeState
from mj.verification.models import VerificationResult


class VolumeStateVerifier:
    """Verifies that observed post-operation volume state satisfies expected conditions."""

    DEFAULT_TOLERANCE_PCT: int = 2

    def verify_action(
        self,
        action: VolumeAction | str,
        observed_state: VolumeState,
        requested_value: float | None = None,
        previous_state: VolumeState | None = None,
    ) -> VerificationResult:
        """Compare requested audio action against observed resulting state."""
        if hasattr(action, "value"):
            act_str = action.value
        else:
            act_str = str(action).lower().strip()

        # 1. Action: GET
        if act_str == VolumeAction.GET.value:
            if 0 <= observed_state.volume <= 100:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Master volume read as {observed_state.volume}%, muted={observed_state.muted}.",
                    expected="Valid volume level [0 - 100]",
                    actual=f"Volume {observed_state.volume}%, Muted={observed_state.muted}",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Observed volume {observed_state.volume}% is outside valid range [0 - 100].",
                expected="Volume between 0 and 100",
                actual=f"{observed_state.volume}%",
                error="Invalid volume percentage observed",
            )

        # 2. Action: SET
        if act_str == VolumeAction.SET.value:
            if requested_value is None:
                return VerificationResult(
                    status=VerificationStatus.FAILED,
                    verified=True,
                    evidence="No target volume was specified for set verification.",
                    expected="Numeric target volume",
                    actual="None",
                    error="Missing requested target value",
                )
            target = round(requested_value)
            diff = abs(observed_state.volume - target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Master volume verified at {observed_state.volume}% (target: {target}%).",
                    expected=f"Volume ~ {target}%",
                    actual=f"{observed_state.volume}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Volume mismatch: expected ~{target}%, observed {observed_state.volume}% (diff: {diff}%).",
                expected=f"{target}%",
                actual=f"{observed_state.volume}%",
                error=f"Volume set verification failed (diff: {diff}%)",
            )

        # 3. Action: INCREASE
        if act_str == VolumeAction.INCREASE.value:
            delta = float(requested_value) if requested_value is not None else 10.0
            prev_vol = previous_state.volume if previous_state else observed_state.volume
            expected_target = min(100, round(prev_vol + delta))
            diff = abs(observed_state.volume - expected_target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Volume increased from {prev_vol}% to {observed_state.volume}% (target: {expected_target}%).",
                    expected=f"Volume ~ {expected_target}%",
                    actual=f"{observed_state.volume}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Volume increase mismatch: expected {expected_target}%, observed {observed_state.volume}%.",
                expected=f"{expected_target}%",
                actual=f"{observed_state.volume}%",
                error="Volume increase verification failed",
            )

        # 4. Action: DECREASE
        if act_str == VolumeAction.DECREASE.value:
            delta = float(requested_value) if requested_value is not None else 10.0
            prev_vol = previous_state.volume if previous_state else observed_state.volume
            expected_target = max(0, round(prev_vol - delta))
            diff = abs(observed_state.volume - expected_target)
            if diff <= self.DEFAULT_TOLERANCE_PCT:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Volume decreased from {prev_vol}% to {observed_state.volume}% (target: {expected_target}%).",
                    expected=f"Volume ~ {expected_target}%",
                    actual=f"{observed_state.volume}%",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence=f"Volume decrease mismatch: expected {expected_target}%, observed {observed_state.volume}%.",
                expected=f"{expected_target}%",
                actual=f"{observed_state.volume}%",
                error="Volume decrease verification failed",
            )

        # 5. Action: MUTE
        if act_str == VolumeAction.MUTE.value:
            if observed_state.muted is True:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Master volume verified as muted (volume: {observed_state.volume}%).",
                    expected="Muted = True",
                    actual="Muted = True",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Mute verification failed: audio is still unmuted.",
                expected="Muted = True",
                actual="Muted = False",
                error="Audio state is unmuted",
            )

        # 6. Action: UNMUTE
        if act_str == VolumeAction.UNMUTE.value:
            if observed_state.muted is False:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified=True,
                    evidence=f"Master volume verified as unmuted (volume: {observed_state.volume}%).",
                    expected="Muted = False",
                    actual="Muted = False",
                )
            return VerificationResult(
                status=VerificationStatus.FAILED,
                verified=True,
                evidence="Unmute verification failed: audio is still muted.",
                expected="Muted = False",
                actual="Muted = True",
                error="Audio state is muted",
            )

        return VerificationResult(
            status=VerificationStatus.UNKNOWN,
            verified=False,
            evidence=f"Unrecognized action '{action}' during volume verification.",
            expected="Known volume action",
            actual=str(action),
        )
