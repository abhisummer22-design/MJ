"""Windows Master Audio and Volume Control package."""

from mj.tools.system.audio.errors import (
    AudioDeviceUnavailableError,
    AudioError,
    AudioErrorCode,
    VolumeOperationTimeoutError,
    VolumeReadFailedError,
    VolumeSetFailedError,
    VolumeValueInvalidError,
    VolumeVerificationFailedError,
)
from mj.tools.system.audio.models import (
    VolumeAction,
    VolumeControlArgs,
    VolumeControlResultData,
    VolumeState,
)
from mj.tools.system.audio.provider import (
    AudioProvider,
    FakeAudioProvider,
    WindowsCoreAudioProvider,
)
from mj.tools.system.audio.service import AudioVolumeService
from mj.tools.system.audio.verifier import VolumeStateVerifier

__all__ = [
    "AudioDeviceUnavailableError",
    "AudioError",
    "AudioErrorCode",
    "AudioProvider",
    "AudioVolumeService",
    "FakeAudioProvider",
    "VolumeAction",
    "VolumeControlArgs",
    "VolumeControlResultData",
    "VolumeOperationTimeoutError",
    "VolumeReadFailedError",
    "VolumeSetFailedError",
    "VolumeState",
    "VolumeStateVerifier",
    "VolumeValueInvalidError",
    "VolumeVerificationFailedError",
    "WindowsCoreAudioProvider",
]
