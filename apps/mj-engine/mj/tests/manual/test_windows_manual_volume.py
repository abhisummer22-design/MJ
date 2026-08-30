"""Real Windows manual tests for Phase 2.7 Volume Control."""

import sys

import pytest

from mj.tools.system.audio import (
    AudioVolumeService,
    VolumeAction,
    VolumeValueInvalidError,
    WindowsCoreAudioProvider,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Requires real Windows host environment")
class TestWindowsManualVolume:
    """Manual test suite executing against real Windows Core Audio endpoint."""

    @classmethod
    def setup_class(cls):
        """Record initial volume state to restore after test suite runs."""
        cls.provider = WindowsCoreAudioProvider()
        cls.service = AudioVolumeService(provider=cls.provider)
        try:
            # Synchronously read initial state
            cls.initial_state = cls.provider._sync_get_state()
        except Exception:  # noqa: BLE001
            cls.initial_state = None

    @classmethod
    def teardown_class(cls):
        """Restore initial Windows master volume state."""
        if cls.initial_state:
            try:
                cls.provider._sync_set_volume(cls.initial_state.volume)
                cls.provider._sync_set_mute(cls.initial_state.muted)
            except Exception:  # noqa: BLE001, S110
                pass

    @pytest.mark.asyncio
    async def test_manual_1_read_current_volume(self):
        """Test 1: Read current master volume level."""
        state = await self.service.get_state()
        assert 0 <= state.volume <= 100
        assert isinstance(state.muted, bool)

    @pytest.mark.asyncio
    async def test_manual_2_set_volume_30_percent(self):
        """Test 2: Set master volume to 30%."""
        res = await self.service.execute_action(action=VolumeAction.SET, value=30)
        assert abs(res.volume - 30) <= 2
        assert res.verified is True

    @pytest.mark.asyncio
    async def test_manual_3_increase_volume_10(self):
        """Test 3: Increase master volume by 10%."""
        prev_state = await self.service.get_state()
        res = await self.service.execute_action(action=VolumeAction.INCREASE, value=10)
        expected = min(100, prev_state.volume + 10)
        assert abs(res.volume - expected) <= 2
        assert res.verified is True

    @pytest.mark.asyncio
    async def test_manual_4_decrease_volume_10(self):
        """Test 4: Decrease master volume by 10%."""
        prev_state = await self.service.get_state()
        res = await self.service.execute_action(action=VolumeAction.DECREASE, value=10)
        expected = max(0, prev_state.volume - 10)
        assert abs(res.volume - expected) <= 2
        assert res.verified is True

    @pytest.mark.asyncio
    async def test_manual_5_mute_master_audio(self):
        """Test 5: Mute master audio output."""
        res = await self.service.execute_action(action=VolumeAction.MUTE)
        assert res.muted is True
        assert res.verified is True

    @pytest.mark.asyncio
    async def test_manual_6_unmute_master_audio(self):
        """Test 6: Unmute master audio output."""
        res = await self.service.execute_action(action=VolumeAction.UNMUTE)
        assert res.muted is False
        assert res.verified is True

    @pytest.mark.asyncio
    async def test_manual_7_lower_boundary_clamp(self):
        """Test 7: Set to 0% and decrease further (clamp at 0)."""
        await self.service.execute_action(action=VolumeAction.SET, value=0)
        res = await self.service.execute_action(action=VolumeAction.DECREASE, value=20)
        assert res.volume == 0

    @pytest.mark.asyncio
    async def test_manual_8_upper_boundary_clamp(self):
        """Test 8: Set to 100% and increase further (clamp at 100)."""
        await self.service.execute_action(action=VolumeAction.SET, value=100)
        res = await self.service.execute_action(action=VolumeAction.INCREASE, value=20)
        assert res.volume == 100

    @pytest.mark.asyncio
    async def test_manual_9_invalid_volume_value(self):
        """Test 9: Invalid volume values outside [0 - 100] are rejected."""
        with pytest.raises(VolumeValueInvalidError):
            await self.service.execute_action(action=VolumeAction.SET, value=150)

    @pytest.mark.asyncio
    async def test_manual_10_mute_state_preservation(self):
        """Test 10: Volume level preserved across mute and unmute cycle."""
        await self.service.execute_action(action=VolumeAction.SET, value=60)
        res_mute = await self.service.execute_action(action=VolumeAction.MUTE)
        assert abs(res_mute.volume - 60) <= 2
        assert res_mute.muted is True

        res_unmute = await self.service.execute_action(action=VolumeAction.UNMUTE)
        assert abs(res_unmute.volume - 60) <= 2
        assert res_unmute.muted is False
