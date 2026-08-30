"""Windows native display and mock providers for brightness control."""

import asyncio
import ctypes
import logging
import sys
from ctypes import Structure, byref, c_ulong, c_void_p, wintypes
from typing import Protocol

from mj.tools.system.display.errors import (
    BrightnessDeviceUnavailableError,
    BrightnessNotSupportedError,
    BrightnessReadFailedError,
    BrightnessSetFailedError,
)
from mj.tools.system.display.models import BrightnessState

logger = logging.getLogger("mj.tools.system.display.provider")


class DisplayBrightnessProvider(Protocol):
    """Protocol defining physical monitor brightness inspection and mutation interface."""

    async def get_state(self) -> BrightnessState:
        """Query primary display brightness level and support status."""
        ...

    async def set_brightness(self, level: int) -> BrightnessState:
        """Set primary display brightness percentage [0 - 100]."""
        ...


class PHYSICAL_MONITOR(Structure):
    _fields_ = [
        ("hPhysicalMonitor", c_void_p),
        ("szPhysicalMonitorDescription", wintypes.WCHAR * 128),
    ]


class WindowsDisplayBrightnessProvider:
    """Native Windows display provider using dxva2 High-Level Monitor APIs via ctypes."""

    def __init__(self) -> None:
        self._dxva2 = None
        self._user32 = None
        if sys.platform == "win32":
            self._dxva2 = ctypes.windll.dxva2
            self._user32 = ctypes.windll.user32

    def _sync_execute_dxva2(self, set_val: int | None = None) -> BrightnessState:
        """Execute query or mutation on primary display physical monitor."""
        if not self._dxva2 or not self._user32 or sys.platform != "win32":
            return BrightnessState(brightness=None, supported=False)

        # MONITOR_DEFAULTTOPRIMARY = 1
        hmon = self._user32.MonitorFromWindow(0, 1)
        if not hmon:
            raise BrightnessDeviceUnavailableError("Failed to obtain primary monitor handle.")

        num_phys = c_ulong()
        hr_num = self._dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, byref(num_phys))
        if not hr_num or num_phys.value == 0:
            return BrightnessState(brightness=None, supported=False)

        mons = (PHYSICAL_MONITOR * num_phys.value)()
        hr_mon = self._dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, num_phys.value, mons)
        if not hr_mon:
            return BrightnessState(brightness=None, supported=False)

        h_phys = mons[0].hPhysicalMonitor
        desc = str(mons[0].szPhysicalMonitorDescription)

        try:
            min_b = c_ulong()
            cur_b = c_ulong()
            max_b = c_ulong()

            hr_get = self._dxva2.GetMonitorBrightness(h_phys, byref(min_b), byref(cur_b), byref(max_b))
            if not hr_get:
                return BrightnessState(
                    brightness=None,
                    supported=False,
                    monitor_name=desc,
                )

            # Mutation: Set Brightness
            if set_val is not None:
                clamped_val = max(min_b.value, min(max_b.value, set_val))
                hr_set = self._dxva2.SetMonitorBrightness(h_phys, c_ulong(clamped_val))
                if not hr_set:
                    raise BrightnessNotSupportedError(
                        f"Monitor '{desc}' does not support software brightness mutation via DDC/CI."
                    )

                # Read back observed state
                read_b = c_ulong()
                hr_read = self._dxva2.GetMonitorBrightness(h_phys, byref(min_b), byref(read_b), byref(max_b))
                if not hr_read:
                    raise BrightnessReadFailedError("Failed to read back brightness after set operation.")

                return BrightnessState(
                    brightness=read_b.value,
                    supported=True,
                    monitor_name=desc,
                    min_brightness=min_b.value,
                    max_brightness=max_b.value,
                )

            return BrightnessState(
                brightness=cur_b.value,
                supported=True,
                monitor_name=desc,
                min_brightness=min_b.value,
                max_brightness=max_b.value,
            )

        finally:
            self._dxva2.DestroyPhysicalMonitors(num_phys.value, mons)

    async def get_state(self) -> BrightnessState:
        return await asyncio.to_thread(self._sync_execute_dxva2)

    async def set_brightness(self, level: int) -> BrightnessState:
        return await asyncio.to_thread(self._sync_execute_dxva2, set_val=level)


class FakeDisplayBrightnessProvider:
    """Configurable mock display provider for unit and integration testing."""

    def __init__(self, initial_brightness: int = 50, is_supported: bool = True) -> None:
        self.brightness = max(0, min(100, initial_brightness)) if initial_brightness is not None else 50
        self.is_supported = is_supported
        self.should_fail_device: bool = False
        self.should_fail_set: bool = False
        self.should_fail_read: bool = False

    async def get_state(self) -> BrightnessState:
        if self.should_fail_device:
            raise BrightnessDeviceUnavailableError("Mock display unavailable")
        if self.should_fail_read:
            raise BrightnessReadFailedError("Mock read failed")
        if not self.is_supported:
            return BrightnessState(brightness=None, supported=False, monitor_name="Mock Unsupported Display")
        return BrightnessState(brightness=self.brightness, supported=True, monitor_name="Mock Primary Display")

    async def set_brightness(self, level: int) -> BrightnessState:
        if self.should_fail_device:
            raise BrightnessDeviceUnavailableError("Mock display unavailable")
        if not self.is_supported:
            raise BrightnessNotSupportedError("Mock display hardware does not support brightness control")
        if self.should_fail_set:
            raise BrightnessSetFailedError(level, "Mock set failed")
        self.brightness = max(0, min(100, int(level)))
        return BrightnessState(brightness=self.brightness, supported=True, monitor_name="Mock Primary Display")
