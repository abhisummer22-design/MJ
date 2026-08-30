"""Display brightness coordination service with task serialization and capability checks."""

import asyncio
import logging

from mj.domain.enums import VerificationStatus
from mj.tools.system.display.errors import (
    BrightnessNotSupportedError,
    BrightnessOperationTimeoutError,
    BrightnessValueInvalidError,
    BrightnessVerificationFailedError,
)
from mj.tools.system.display.models import (
    BrightnessAction,
    BrightnessControlResultData,
    BrightnessState,
)
from mj.tools.system.display.provider import (
    DisplayBrightnessProvider,
    WindowsDisplayBrightnessProvider,
)
from mj.tools.system.display.verifier import BrightnessStateVerifier

logger = logging.getLogger("mj.tools.system.display.service")


class DisplayBrightnessService:
    """Master service coordinating display brightness queries, mutations, serialization, and verification."""

    DEFAULT_STEP: float = 10.0

    def __init__(
        self,
        provider: DisplayBrightnessProvider | None = None,
        verifier: BrightnessStateVerifier | None = None,
    ) -> None:
        self.provider = provider or WindowsDisplayBrightnessProvider()
        self.verifier = verifier or BrightnessStateVerifier()
        self._lock = asyncio.Lock()

    async def get_state(self) -> BrightnessState:
        """Query current primary display brightness state."""
        return await self.provider.get_state()

    async def execute_action(
        self,
        action: BrightnessAction | str,
        value: float | None = None,
        timeout_seconds: float = 5.0,
        dry_run: bool = False,
    ) -> BrightnessControlResultData:
        """Execute a brightness action with serialization, capability detection, and verification."""
        if hasattr(action, "value"):
            act_str = action.value
        else:
            act_str = str(action).lower().strip()

        async with self._lock:
            try:
                return await asyncio.wait_for(
                    self._execute_locked(act_str, value, dry_run=dry_run),
                    timeout=timeout_seconds,
                )
            except TimeoutError as err:
                raise BrightnessOperationTimeoutError(act_str, timeout_seconds) from err

    async def _execute_locked(
        self,
        action: str,
        value: float | None,
        dry_run: bool = False,
    ) -> BrightnessControlResultData:
        """Internal execution under serialization lock."""
        # 1. Action: GET
        if action == BrightnessAction.GET.value:
            if dry_run:
                return BrightnessControlResultData(
                    action=action,
                    brightness=50,
                    supported=True,
                    status="COMPLETED",
                    verified=True,
                )
            current_state = await self.provider.get_state()
            v_res = self.verifier.verify_action(BrightnessAction.GET, current_state)
            if not current_state.supported:
                return BrightnessControlResultData(
                    action=action,
                    brightness=None,
                    supported=False,
                    status="FAILED",
                    verified=True,
                    error_code="BRIGHTNESS_NOT_SUPPORTED",
                    monitor_name=current_state.monitor_name,
                )
            return BrightnessControlResultData(
                action=action,
                brightness=current_state.brightness,
                supported=True,
                status="COMPLETED",
                verified=v_res.verified and v_res.status == VerificationStatus.VERIFIED,
                monitor_name=current_state.monitor_name,
            )

        # 2. Input validation for mutation actions
        if action == BrightnessAction.SET.value:
            if value is None:
                raise BrightnessValueInvalidError(value, "Set action requires a numeric value.")
            if value < 0 or value > 100:
                raise BrightnessValueInvalidError(value, f"Brightness value must be between 0 and 100 (got {value}).")
        elif action in {BrightnessAction.INCREASE.value, BrightnessAction.DECREASE.value}:
            if value is not None and (value < 0 or value > 100):
                raise BrightnessValueInvalidError(value, f"Brightness delta must be between 0 and 100 (got {value}).")

        # 3. Check capability & initial state before mutation
        if dry_run:
            initial_state = BrightnessState(brightness=50, supported=True, monitor_name="Simulated Display")
        else:
            initial_state = await self.provider.get_state()

        if not initial_state.supported:
            raise BrightnessNotSupportedError(
                f"Display '{initial_state.monitor_name or 'Default'}' does not support software brightness control."
            )

        prev_val = initial_state.brightness if initial_state.brightness is not None else 50
        target_brightness = prev_val

        # 4. Compute target values
        if action == BrightnessAction.SET.value:
            target_brightness = round(value)  # type: ignore

        elif action == BrightnessAction.INCREASE.value:
            delta = float(value) if value is not None else self.DEFAULT_STEP
            target_brightness = min(100, round(prev_val + delta))

        elif action == BrightnessAction.DECREASE.value:
            delta = float(value) if value is not None else self.DEFAULT_STEP
            target_brightness = max(0, round(prev_val - delta))

        if dry_run:
            return BrightnessControlResultData(
                action=action,
                brightness=target_brightness,
                supported=True,
                previous_brightness=prev_val,
                requested_value=value,
                status="COMPLETED",
                verified=True,
                monitor_name=initial_state.monitor_name,
            )

        # 4. Perform mutation via provider
        observed_state = await self.provider.set_brightness(target_brightness)

        # 5. Verify observed state
        v_res = self.verifier.verify_action(
            action=action,
            observed_state=observed_state,
            requested_value=value if value is not None else (target_brightness if action == BrightnessAction.SET.value else None),
            previous_state=initial_state,
        )

        if not v_res.verified or v_res.status != VerificationStatus.VERIFIED:
            raise BrightnessVerificationFailedError(
                expected=v_res.expected,
                actual=v_res.actual,
                reason=v_res.evidence,
            )

        return BrightnessControlResultData(
            action=action,
            brightness=observed_state.brightness,
            supported=observed_state.supported,
            previous_brightness=prev_val,
            requested_value=value,
            status="COMPLETED",
            verified=True,
            monitor_name=observed_state.monitor_name,
        )
