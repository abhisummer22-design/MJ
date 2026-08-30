"""Windows Display and Brightness Control package."""

from mj.tools.system.display.errors import (
    BrightnessDeviceUnavailableError,
    BrightnessErrorCode,
    BrightnessNotSupportedError,
    BrightnessOperationTimeoutError,
    BrightnessReadFailedError,
    BrightnessSetFailedError,
    BrightnessValueInvalidError,
    BrightnessVerificationFailedError,
    DisplayBrightnessError,
    MultiMonitorBrightnessNotSupportedError,
)
from mj.tools.system.display.models import (
    BrightnessAction,
    BrightnessControlArgs,
    BrightnessControlResultData,
    BrightnessState,
)
from mj.tools.system.display.provider import (
    DisplayBrightnessProvider,
    FakeDisplayBrightnessProvider,
    WindowsDisplayBrightnessProvider,
)
from mj.tools.system.display.service import DisplayBrightnessService
from mj.tools.system.display.verifier import BrightnessStateVerifier

__all__ = [
    "BrightnessAction",
    "BrightnessControlArgs",
    "BrightnessControlResultData",
    "BrightnessDeviceUnavailableError",
    "BrightnessErrorCode",
    "BrightnessNotSupportedError",
    "BrightnessOperationTimeoutError",
    "BrightnessReadFailedError",
    "BrightnessSetFailedError",
    "BrightnessState",
    "BrightnessStateVerifier",
    "BrightnessValueInvalidError",
    "BrightnessVerificationFailedError",
    "DisplayBrightnessError",
    "DisplayBrightnessProvider",
    "DisplayBrightnessService",
    "FakeDisplayBrightnessProvider",
    "MultiMonitorBrightnessNotSupportedError",
    "WindowsDisplayBrightnessProvider",
]
