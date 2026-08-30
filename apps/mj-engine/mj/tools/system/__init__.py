"""Windows System Tool Foundation package."""

from mj.tools.system.adapters import BaseSystemAdapter, FakeSystemAdapter, WindowsAdapter
from mj.tools.system.capabilities import (
    CapabilityRegistry,
    get_default_capability_registry,
)
from mj.tools.system.errors import (
    DependencyMissingError,
    NotImplementedSystemError,
    SystemInvalidInputError,
    SystemOperationFailedError,
    SystemOperationTimeoutError,
    SystemPermissionDeniedError,
    SystemToolError,
    SystemToolErrorCode,
    SystemUnavailableError,
    SystemVerificationFailedError,
    UnsupportedPlatformError,
)
from mj.tools.system.interface import BaseSystemTool
from mj.tools.system.models import (
    CapabilityState,
    DependencyStatus,
    PlatformType,
    SystemCapability,
    SystemDependency,
    SystemStatus,
    SystemStatusState,
    SystemToolResult,
)
from mj.tools.system.verification import BaseSystemVerifier, SystemVerifier

__all__ = [
    "BaseSystemAdapter",
    "BaseSystemTool",
    "BaseSystemVerifier",
    "CapabilityRegistry",
    "CapabilityState",
    "DependencyMissingError",
    "DependencyStatus",
    "FakeSystemAdapter",
    "get_default_capability_registry",
    "NotImplementedSystemError",
    "PlatformType",
    "SystemCapability",
    "SystemDependency",
    "SystemInvalidInputError",
    "SystemOperationFailedError",
    "SystemOperationTimeoutError",
    "SystemPermissionDeniedError",
    "SystemStatus",
    "SystemStatusState",
    "SystemToolError",
    "SystemToolErrorCode",
    "SystemToolResult",
    "SystemUnavailableError",
    "SystemVerificationFailedError",
    "SystemVerifier",
    "UnsupportedPlatformError",
    "WindowsAdapter",
]
