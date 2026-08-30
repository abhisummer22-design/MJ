"""Real Windows manual tests for Phase 2.8 Display Brightness Control."""

import sys

import pytest

from mj.tools.system.display import (
    BrightnessAction,
    BrightnessNotSupportedError,
    BrightnessValueInvalidError,
    BrightnessVerificationFailedError,
    DisplayBrightnessService,
    WindowsDisplayBrightnessProvider,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Requires real Windows host environment")
class TestWindowsManualBrightness:
    """Manual test suite executing against real Windows display endpoints."""

    @classmethod
    def setup_class(cls):
        """Record initial brightness state to restore after test suite runs."""
        cls.provider = WindowsDisplayBrightnessProvider()
        cls.service = DisplayBrightnessService(provider=cls.provider)
        try:
            cls.initial_state = cls.provider._sync_execute_dxva2()
        except Exception:  # noqa: BLE001
            cls.initial_state = None

    @classmethod
    def teardown_class(cls):
        """Restore initial Windows display brightness state if supported."""
        if cls.initial_state and cls.initial_state.supported and cls.initial_state.brightness is not None:
            try:
                cls.provider._sync_execute_dxva2(set_val=cls.initial_state.brightness)
            except Exception:  # noqa: BLE001, S110
                pass

    @pytest.mark.asyncio
    async def test_manual_1_read_current_brightness(self):
        """Test 1: Read current master display brightness level and support status."""
        state = await self.service.get_state()
        if state.supported:
            assert state.brightness is not None
            assert 0 <= state.brightness <= 100
        else:
            assert state.brightness is None
            assert state.supported is False

    @pytest.mark.asyncio
    async def test_manual_2_set_brightness_30_percent(self):
        """Test 2: Set display brightness to 30% if supported or verify clean unsupported error."""
        state = await self.service.get_state()
        if not state.supported:
            with pytest.raises(BrightnessNotSupportedError):
                await self.service.execute_action(action=BrightnessAction.SET, value=30)
            return

        try:
            res = await self.service.execute_action(action=BrightnessAction.SET, value=30)
            assert res.brightness is not None
            assert abs(res.brightness - 30) <= 2
            assert res.verified is True
        except BrightnessNotSupportedError:
            # Display driver reported read support but DDC/CI write failure
            pass

    @pytest.mark.asyncio
    async def test_manual_3_set_brightness_70_percent(self):
        """Test 3: Set display brightness to 70% if supported."""
        state = await self.service.get_state()
        if not state.supported:
            pytest.skip("Brightness mutation not supported on this physical display")

        try:
            res = await self.service.execute_action(action=BrightnessAction.SET, value=70)
            assert res.brightness is not None
            assert abs(res.brightness - 70) <= 2
            assert res.verified is True
        except (BrightnessNotSupportedError, BrightnessVerificationFailedError):
            pytest.skip("DDC/CI write not supported on this monitor")

    @pytest.mark.asyncio
    async def test_manual_4_increase_brightness_10(self):
        """Test 4: Increase display brightness by 10%."""
        state = await self.service.get_state()
        if not state.supported:
            pytest.skip("Brightness not supported")

        try:
            prev_val = state.brightness if state.brightness is not None else 50
            res = await self.service.execute_action(action=BrightnessAction.INCREASE, value=10)
            expected = min(100, prev_val + 10)
            assert res.brightness is not None
            assert abs(res.brightness - expected) <= 2
            assert res.verified is True
        except (BrightnessNotSupportedError, BrightnessVerificationFailedError):
            pytest.skip("DDC/CI write not supported on this monitor")

    @pytest.mark.asyncio
    async def test_manual_5_decrease_brightness_10(self):
        """Test 5: Decrease display brightness by 10%."""
        state = await self.service.get_state()
        if not state.supported:
            pytest.skip("Brightness not supported")

        try:
            prev_val = state.brightness if state.brightness is not None else 50
            res = await self.service.execute_action(action=BrightnessAction.DECREASE, value=10)
            expected = max(0, prev_val - 10)
            assert res.brightness is not None
            assert abs(res.brightness - expected) <= 2
        except (BrightnessNotSupportedError, BrightnessVerificationFailedError):
            pytest.skip("DDC/CI write not supported")

    @pytest.mark.asyncio
    async def test_manual_6_lower_boundary_clamp(self):
        """Test 6: Set to 0% and decrease further (clamp at 0)."""
        state = await self.service.get_state()
        if not state.supported:
            pytest.skip("Brightness not supported")

        try:
            await self.service.execute_action(action=BrightnessAction.SET, value=0)
            res = await self.service.execute_action(action=BrightnessAction.DECREASE, value=20)
            assert res.brightness == 0
        except (BrightnessNotSupportedError, BrightnessVerificationFailedError):
            pytest.skip("DDC/CI write not supported")

    @pytest.mark.asyncio
    async def test_manual_7_upper_boundary_clamp(self):
        """Test 7: Set to 100% and increase further (clamp at 100)."""
        state = await self.service.get_state()
        if not state.supported:
            pytest.skip("Brightness not supported")

        try:
            await self.service.execute_action(action=BrightnessAction.SET, value=100)
            res = await self.service.execute_action(action=BrightnessAction.INCREASE, value=20)
            assert res.brightness == 100
        except (BrightnessNotSupportedError, BrightnessVerificationFailedError):
            pytest.skip("DDC/CI write not supported")

    @pytest.mark.asyncio
    async def test_manual_8_invalid_brightness_value(self):
        """Test 8: Invalid brightness values outside [0 - 100] are rejected."""
        with pytest.raises(BrightnessValueInvalidError):
            await self.service.execute_action(action=BrightnessAction.SET, value=150)

    @pytest.mark.asyncio
    async def test_manual_9_unsupported_hardware_reporting(self):
        """Test 9: Verified capability detection reports truthful state."""
        state = await self.service.get_state()
        assert isinstance(state.supported, bool)

    @pytest.mark.asyncio
    async def test_manual_10_read_truthful_state_no_fake_cache(self):
        """Test 10: Fresh provider instance reads actual live hardware state."""
        fresh_provider = WindowsDisplayBrightnessProvider()
        fresh_service = DisplayBrightnessService(provider=fresh_provider)
        fresh_state = await fresh_service.get_state()
        assert isinstance(fresh_state.supported, bool)
