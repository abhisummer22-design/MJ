"""Master audio volume coordination service with task serialization and verification."""

import asyncio
import logging

from mj.domain.enums import VerificationStatus
from mj.tools.system.audio.errors import (
    VolumeOperationTimeoutError,
    VolumeValueInvalidError,
    VolumeVerificationFailedError,
)
from mj.tools.system.audio.models import (
    VolumeAction,
    VolumeControlResultData,
    VolumeState,
)
from mj.tools.system.audio.provider import (
    AudioProvider,
    WindowsCoreAudioProvider,
)
from mj.tools.system.audio.verifier import VolumeStateVerifier

logger = logging.getLogger("mj.tools.system.audio.service")


class AudioVolumeService:
    """Master service coordinating volume state queries, mutations, serialization, and verification."""

    DEFAULT_STEP: float = 10.0

    def __init__(
        self,
        provider: AudioProvider | None = None,
        verifier: VolumeStateVerifier | None = None,
    ) -> None:
        self.provider = provider or WindowsCoreAudioProvider()
        self.verifier = verifier or VolumeStateVerifier()
        self._lock = asyncio.Lock()

    async def get_state(self) -> VolumeState:
        """Query current master volume state."""
        return await self.provider.get_state()

    async def execute_action(
        self,
        action: VolumeAction | str,
        value: float | None = None,
        timeout_seconds: float = 5.0,
        dry_run: bool = False,
    ) -> VolumeControlResultData:
        """Execute a volume action with serialization, observation, and verification.

        Args:
            action: Operation ('get', 'set', 'increase', 'decrease', 'mute', 'unmute').
            value: Optional target volume or delta.
            timeout_seconds: Bounded execution timeout.
            dry_run: If True, simulate execution without modifying system state.

        Returns:
            VolumeControlResultData containing resulting state and verification metadata.
        """
        if hasattr(action, "value"):
            act_str = action.value
        else:
            act_str = str(action).lower().strip()

        # Serialization lock to prevent race conditions during relative volume updates
        async with self._lock:
            try:
                return await asyncio.wait_for(
                    self._execute_locked(act_str, value, dry_run=dry_run),
                    timeout=timeout_seconds,
                )
            except TimeoutError as err:
                raise VolumeOperationTimeoutError(act_str, timeout_seconds) from err

    async def _execute_locked(
        self,
        action: str,
        value: float | None,
        dry_run: bool = False,
    ) -> VolumeControlResultData:
        """Internal execution under serialization lock."""
        # 1. Action: GET
        if action == VolumeAction.GET.value:
            if dry_run:
                return VolumeControlResultData(
                    action=action,
                    volume=50,
                    muted=False,
                    status="COMPLETED",
                    verified=True,
                )
            current_state = await self.provider.get_state()
            v_res = self.verifier.verify_action(VolumeAction.GET, current_state)
            return VolumeControlResultData(
                action=action,
                volume=current_state.volume,
                muted=current_state.muted,
                status="COMPLETED",
                verified=v_res.verified and v_res.status == VerificationStatus.VERIFIED,
            )

        # 2. Query initial state for relative actions and result tracking
        if dry_run:
            initial_state = VolumeState(volume=50, muted=False)
        else:
            initial_state = await self.provider.get_state()

        target_volume = initial_state.volume
        target_mute = initial_state.muted

        # 3. Compute target values
        if action == VolumeAction.SET.value:
            if value is None:
                raise VolumeValueInvalidError(value, "Set action requires a numeric value.")
            if value < 0 or value > 100:
                raise VolumeValueInvalidError(value, f"Volume value must be between 0 and 100 (got {value}).")
            target_volume = round(value)

        elif action == VolumeAction.INCREASE.value:
            if value is not None and (value < 0 or value > 100):
                raise VolumeValueInvalidError(value, f"Volume delta must be between 0 and 100 (got {value}).")
            delta = float(value) if value is not None else self.DEFAULT_STEP
            target_volume = min(100, round(initial_state.volume + delta))

        elif action == VolumeAction.DECREASE.value:
            if value is not None and (value < 0 or value > 100):
                raise VolumeValueInvalidError(value, f"Volume delta must be between 0 and 100 (got {value}).")
            delta = float(value) if value is not None else self.DEFAULT_STEP
            target_volume = max(0, round(initial_state.volume - delta))

        elif action == VolumeAction.MUTE.value:
            target_mute = True

        elif action == VolumeAction.UNMUTE.value:
            target_mute = False

        if dry_run:
            return VolumeControlResultData(
                action=action,
                volume=target_volume,
                muted=target_mute,
                previous_volume=initial_state.volume,
                previous_muted=initial_state.muted,
                requested_value=value,
                status="COMPLETED",
                verified=True,
            )

        # 4. Perform mutation via provider
        if action in {VolumeAction.SET.value, VolumeAction.INCREASE.value, VolumeAction.DECREASE.value}:
            observed_state = await self.provider.set_volume(target_volume)
        elif action in {VolumeAction.MUTE.value, VolumeAction.UNMUTE.value}:
            observed_state = await self.provider.set_mute(target_mute)
        else:
            observed_state = await self.provider.get_state()

        # 5. Verify observed state
        v_res = self.verifier.verify_action(
            action=action,
            observed_state=observed_state,
            requested_value=value if value is not None else (target_volume if action == VolumeAction.SET.value else None),
            previous_state=initial_state,
        )

        if not v_res.verified or v_res.status != VerificationStatus.VERIFIED:
            raise VolumeVerificationFailedError(
                expected=v_res.expected,
                actual=v_res.actual,
                reason=v_res.evidence,
            )

        return VolumeControlResultData(
            action=action,
            volume=observed_state.volume,
            muted=observed_state.muted,
            previous_volume=initial_state.volume,
            previous_muted=initial_state.muted,
            requested_value=value,
            status="COMPLETED",
            verified=True,
        )
