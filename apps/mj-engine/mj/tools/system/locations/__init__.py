"""File Explorer and System Location Navigation subsystem."""

from mj.tools.system.locations.errors import (
    DriveNotAccessibleError,
    DriveNotFoundError,
    FileExplorerOpenFailedError,
    FileExplorerTimeoutError,
    InvalidLocationError,
    KnownFolderUnavailableError,
    LocationError,
    LocationErrorCode,
    LocationNotFoundError,
    LocationVerificationFailedError,
)
from mj.tools.system.locations.launcher import LocationLauncher
from mj.tools.system.locations.models import (
    LocationCandidate,
    LocationLaunchResultData,
    LocationRecord,
    LocationResolutionResult,
    OpenLocationArgs,
    TargetType,
)
from mj.tools.system.locations.resolver import LocationResolver
from mj.tools.system.locations.validator import LocationTargetValidator
from mj.tools.system.locations.verifier import LocationLaunchVerifier

__all__ = [
    "DriveNotAccessibleError",
    "DriveNotFoundError",
    "FileExplorerOpenFailedError",
    "FileExplorerTimeoutError",
    "InvalidLocationError",
    "KnownFolderUnavailableError",
    "LocationCandidate",
    "LocationError",
    "LocationErrorCode",
    "LocationLaunchResultData",
    "LocationLaunchVerifier",
    "LocationLauncher",
    "LocationNotFoundError",
    "LocationRecord",
    "LocationResolutionResult",
    "LocationResolver",
    "LocationTargetValidator",
    "LocationVerificationFailedError",
    "OpenLocationArgs",
    "TargetType",
]
