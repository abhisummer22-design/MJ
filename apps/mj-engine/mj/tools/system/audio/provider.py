"""Windows Core Audio and Fake Audio providers for volume control."""

import asyncio
import ctypes
import logging
import sys
from ctypes import (
    POINTER,
    WINFUNCTYPE,
    Structure,
    byref,
    c_float,
    c_int,
    c_long,
    c_ulong,
    c_ushort,
    c_void_p,
    c_wchar_p,
)
from typing import Protocol

from mj.tools.system.audio.errors import (
    AudioDeviceUnavailableError,
    AudioError,
    VolumeReadFailedError,
    VolumeSetFailedError,
)
from mj.tools.system.audio.models import VolumeState

logger = logging.getLogger("mj.tools.system.audio.provider")


class AudioProvider(Protocol):
    """Protocol defining audio endpoint inspection and mutation interface."""

    async def get_state(self) -> VolumeState:
        """Query current master volume level and mute state."""
        ...

    async def set_volume(self, level: int) -> VolumeState:
        """Set master volume percentage [0 - 100]."""
        ...

    async def set_mute(self, is_muted: bool) -> VolumeState:
        """Set master mute state."""
        ...


class GUID(Structure):
    _fields_ = [
        ("Data1", c_ulong),
        ("Data2", c_ushort),
        ("Data3", c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class WindowsCoreAudioProvider:
    """Native Windows Core Audio COM provider communicating with ISimpleAudioVolume via ctypes."""

    CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
    IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
    IID_IAUDIO_SESSION_MANAGER = "{BFA971F1-4D5E-40BB-935E-967039BFBEE4}"

    def __init__(self) -> None:
        self._ole32 = None
        if sys.platform == "win32":
            self._ole32 = ctypes.windll.ole32

    def _parse_guid(self, guid_str: str) -> GUID:
        g = GUID()
        if self._ole32:
            self._ole32.IIDFromString(c_wchar_p(guid_str), byref(g))
        return g

    def _release(self, ptr: c_void_p) -> None:
        """Invoke IUnknown::Release on a COM interface pointer."""
        if ptr and ptr.value:
            try:
                vtable = ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents
                release_fn = WINFUNCTYPE(c_ulong, c_void_p)(vtable[2])
                release_fn(ptr)
            except Exception:  # noqa: BLE001, S110
                pass

    def _sync_execute_core_audio(
        self,
        set_vol: float | None = None,
        set_mute_val: bool | None = None,
    ) -> VolumeState:
        """Execute atomic query/mutation on Windows default Core Audio endpoint."""
        if not self._ole32 or sys.platform != "win32":
            raise AudioDeviceUnavailableError("Windows Core Audio is only available on Windows.")

        # Initialize COM on current worker thread
        self._ole32.CoInitialize(None)

        clsid_enum = self._parse_guid(self.CLSID_MM_DEVICE_ENUMERATOR)
        iid_enum = self._parse_guid(self.IID_IMM_DEVICE_ENUMERATOR)
        iid_mgr = self._parse_guid(self.IID_IAUDIO_SESSION_MANAGER)

        enum_ptr = c_void_p()
        dev_ptr = c_void_p()
        mgr_ptr = c_void_p()
        vol_ptr = c_void_p()

        try:
            hr = self._ole32.CoCreateInstance(byref(clsid_enum), None, 1, byref(iid_enum), byref(enum_ptr))
            if hr != 0 or not enum_ptr.value:
                raise AudioDeviceUnavailableError(f"Failed to create IMMDeviceEnumerator (HR: {hex(hr & 0xFFFFFFFF)})")

            vtable_enum = ctypes.cast(enum_ptr, POINTER(POINTER(c_void_p))).contents
            get_default_endpoint = WINFUNCTYPE(c_long, c_void_p, c_int, c_int, POINTER(c_void_p))(vtable_enum[4])

            hr = get_default_endpoint(enum_ptr, 0, 0, byref(dev_ptr))
            if hr != 0 or not dev_ptr.value:
                raise AudioDeviceUnavailableError("No active default audio playback device detected.")

            vtable_dev = ctypes.cast(dev_ptr, POINTER(POINTER(c_void_p))).contents
            activate = WINFUNCTYPE(c_long, c_void_p, POINTER(GUID), c_ulong, c_void_p, POINTER(c_void_p))(
                vtable_dev[3]
            )

            hr = activate(dev_ptr, byref(iid_mgr), 23, None, byref(mgr_ptr))
            if hr != 0 or not mgr_ptr.value:
                raise AudioDeviceUnavailableError(f"Failed to activate audio session manager (HR: {hex(hr & 0xFFFFFFFF)})")

            vtable_mgr = ctypes.cast(mgr_ptr, POINTER(POINTER(c_void_p))).contents
            get_simple_vol = WINFUNCTYPE(c_long, c_void_p, POINTER(GUID), c_ulong, POINTER(c_void_p))(
                vtable_mgr[4]
            )

            hr = get_simple_vol(mgr_ptr, None, 0, byref(vol_ptr))
            if hr != 0 or not vol_ptr.value:
                raise AudioDeviceUnavailableError(f"Failed to obtain ISimpleAudioVolume (HR: {hex(hr & 0xFFFFFFFF)})")

            vtable_vol = ctypes.cast(vol_ptr, POINTER(POINTER(c_void_p))).contents
            set_master_vol_fn = WINFUNCTYPE(c_long, c_void_p, c_float, POINTER(GUID))(vtable_vol[3])
            get_master_vol_fn = WINFUNCTYPE(c_long, c_void_p, POINTER(c_float))(vtable_vol[4])
            set_mute_fn = WINFUNCTYPE(c_long, c_void_p, c_int, POINTER(GUID))(vtable_vol[5])
            get_mute_fn = WINFUNCTYPE(c_long, c_void_p, POINTER(c_int))(vtable_vol[6])

            # Mutation: Set Volume
            if set_vol is not None:
                scalar_val = max(0.0, min(1.0, float(set_vol) / 100.0))
                hr_set = set_master_vol_fn(vol_ptr, c_float(scalar_val), None)
                if hr_set != 0:
                    raise VolumeSetFailedError(set_vol, f"SetMasterVolume failed (HR: {hex(hr_set & 0xFFFFFFFF)})")

            # Mutation: Set Mute
            if set_mute_val is not None:
                hr_mute_set = set_mute_fn(vol_ptr, 1 if set_mute_val else 0, None)
                if hr_mute_set != 0:
                    raise AudioError(f"SetMute failed (HR: {hex(hr_mute_set & 0xFFFFFFFF)})")

            # Read back state
            read_vol = c_float()
            hr_read = get_master_vol_fn(vol_ptr, byref(read_vol))
            if hr_read != 0:
                raise VolumeReadFailedError(f"GetMasterVolume failed (HR: {hex(hr_read & 0xFFFFFFFF)})")

            read_mute = c_int()
            hr_mute_read = get_mute_fn(vol_ptr, byref(read_mute))
            if hr_mute_read != 0:
                raise VolumeReadFailedError(f"GetMute failed (HR: {hex(hr_mute_read & 0xFFFFFFFF)})")

            actual_pct = round(read_vol.value * 100.0)
            return VolumeState(volume=max(0, min(100, actual_pct)), muted=bool(read_mute.value))

        finally:
            # Release all COM interfaces in reverse order before CoUninitialize
            self._release(vol_ptr)
            self._release(mgr_ptr)
            self._release(dev_ptr)
            self._release(enum_ptr)
            if self._ole32:
                self._ole32.CoUninitialize()

    async def get_state(self) -> VolumeState:
        return await asyncio.to_thread(self._sync_execute_core_audio)

    async def set_volume(self, level: int) -> VolumeState:
        return await asyncio.to_thread(self._sync_execute_core_audio, set_vol=level)

    async def set_mute(self, is_muted: bool) -> VolumeState:
        return await asyncio.to_thread(self._sync_execute_core_audio, set_mute_val=is_muted)


class FakeAudioProvider:
    """Configurable mock audio provider for deterministic unit and integration testing."""

    def __init__(self, initial_volume: int = 50, initial_muted: bool = False) -> None:
        self.volume = max(0, min(100, initial_volume))
        self.muted = initial_muted
        self.should_fail_device: bool = False
        self.should_fail_set: bool = False
        self.should_fail_read: bool = False

    async def get_state(self) -> VolumeState:
        if self.should_fail_device:
            raise AudioDeviceUnavailableError("Mock audio device unavailable")
        if self.should_fail_read:
            raise VolumeReadFailedError("Mock read error")
        return VolumeState(volume=self.volume, muted=self.muted)

    async def set_volume(self, level: int) -> VolumeState:
        if self.should_fail_device:
            raise AudioDeviceUnavailableError("Mock audio device unavailable")
        if self.should_fail_set:
            raise VolumeSetFailedError(level, "Mock set error")
        self.volume = max(0, min(100, int(level)))
        return VolumeState(volume=self.volume, muted=self.muted)

    async def set_mute(self, is_muted: bool) -> VolumeState:
        if self.should_fail_device:
            raise AudioDeviceUnavailableError("Mock audio device unavailable")
        self.muted = is_muted
        return VolumeState(volume=self.volume, muted=self.muted)
