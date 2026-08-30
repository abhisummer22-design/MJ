"""Data models and API schemas for the Windows System Tool Foundation."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import utc_now


class PlatformType(str, Enum):
    """Supported operating system platforms."""

    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"
    UNSUPPORTED = "unsupported"


class SystemStatusState(str, Enum):
    """Operational health state of the system tool foundation."""

    READY = "READY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


class CapabilityState(str, Enum):
    """Availability state for specific system capabilities."""

    AVAILABLE = "available"
    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    NOT_IMPLEMENTED = "not_implemented"


class DependencyStatus(str, Enum):
    """Status indicator for external system dependencies."""

    AVAILABLE = "available"
    MISSING = "missing"


class SystemCapability(BaseModel):
    """Metadata describing a specific system tool capability."""

    name: str = Field(..., description="Capability name (e.g. 'applications', 'filesystem')")
    available: bool = Field(default=False, description="Whether capability is currently operational")
    state: CapabilityState = Field(
        default=CapabilityState.NOT_IMPLEMENTED,
        description="Granular lifecycle state of the capability",
    )
    description: str = Field(default="", description="Human-readable capability description")
    reason: str | None = Field(default=None, description="Explanation if disabled or unimplemented")


class SystemDependency(BaseModel):
    """Status record for a required or optional system library/package."""

    name: str = Field(..., description="Dependency package name (e.g. 'pywin32', 'psutil')")
    available: bool = Field(..., description="Whether dependency is importable and functional")
    version: str | None = Field(default=None, description="Installed package version if available")
    status: DependencyStatus = Field(..., description="Summary status: available or missing")
    error: str | None = Field(default=None, description="Import or load error message if missing")


class SystemStatus(BaseModel):
    """API payload reporting system platform, adapter, dependencies, and capabilities."""

    platform: str = Field(..., description="Operating system platform name (e.g. 'windows')")
    adapter: str = Field(..., description="Active system adapter class name (e.g. 'WindowsAdapter')")
    status: SystemStatusState = Field(..., description="Overall readiness: READY, DEGRADED, or UNAVAILABLE")
    available: bool = Field(..., description="Whether base system operations are available")
    dependencies: dict[str, str] = Field(
        default_factory=dict,
        description="Quick dictionary map of dependency availability (e.g. {'pywin32': 'missing'})",
    )
    dependency_details: dict[str, SystemDependency] = Field(
        default_factory=dict,
        description="Detailed dependency records with versions and errors",
    )
    capabilities: dict[str, SystemCapability] = Field(
        default_factory=dict,
        description="Discovered system capability map",
    )
    timestamp: datetime = Field(default_factory=utc_now, description="Report generation timestamp")


class SystemToolResult(BaseModel):
    """Structured output returned by system tools and adapters."""

    success: bool = Field(..., description="Whether system operation completed successfully")
    status: str = Field(default="COMPLETED", description="Terminal state (e.g. COMPLETED, FAILED, TIMEOUT)")
    data: dict[str, Any] = Field(default_factory=dict, description="Structured execution payload")
    verification_status: str = Field(default="NOT_REQUIRED", description="Post-condition verification outcome")
    error: str | None = Field(default=None, description="Human-readable error description if failed")
    error_code: str | None = Field(default=None, description="Machine-readable error code")
    retryable: bool = Field(default=False, description="Whether the operation is safe to retry")
