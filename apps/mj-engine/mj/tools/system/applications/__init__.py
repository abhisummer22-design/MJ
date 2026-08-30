"""Application discovery, resolution, validation, launch, and verification package."""

from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.applications.errors import (
    ApplicationAmbiguousError,
    ApplicationErrorCode,
    ApplicationLaunchError,
    ApplicationLaunchFailedError,
    ApplicationLaunchTimeoutError,
    ApplicationNotFoundError,
    ApplicationPathNotFoundError,
    ApplicationProcessNotDetectedError,
    ApplicationTargetInvalidError,
    ApplicationVerificationFailedError,
)
from mj.tools.system.applications.launcher import ApplicationLauncher
from mj.tools.system.applications.models import (
    ApplicationCandidate,
    ApplicationRecord,
    LaunchResultData,
    OpenApplicationArgs,
    ResolutionResult,
)
from mj.tools.system.applications.resolver import ApplicationResolver
from mj.tools.system.applications.validator import LaunchTargetValidator
from mj.tools.system.applications.verifier import ApplicationLaunchVerifier

__all__ = [
    "ApplicationAmbiguousError",
    "ApplicationCandidate",
    "ApplicationDiscoveryService",
    "ApplicationErrorCode",
    "ApplicationLaunchError",
    "ApplicationLaunchFailedError",
    "ApplicationLaunchTimeoutError",
    "ApplicationLaunchVerifier",
    "ApplicationLauncher",
    "ApplicationNotFoundError",
    "ApplicationPathNotFoundError",
    "ApplicationProcessNotDetectedError",
    "ApplicationRecord",
    "ApplicationResolver",
    "ApplicationTargetInvalidError",
    "ApplicationVerificationFailedError",
    "LaunchResultData",
    "LaunchTargetValidator",
    "OpenApplicationArgs",
    "ResolutionResult",
]
