"""Windows Task Manager & System Resource Overview subsystem (Phase 2.10)."""

from mj.tools.system.overview.errors import (
    CpuMetricUnavailableError,
    MemoryMetricUnavailableError,
    SystemOverviewError,
    SystemOverviewErrorCode,
    SystemOverviewTimeoutError,
)
from mj.tools.system.overview.health import (
    HealthClassifier,
    HealthThresholds,
    format_uptime,
)
from mj.tools.system.overview.models import (
    DiskOverview,
    HealthStatus,
    OverviewAction,
    SystemOverviewArgs,
    SystemOverviewResultData,
)
from mj.tools.system.overview.provider import (
    BaseSystemResourceProvider,
    FakeSystemResourceProvider,
    WindowsSystemResourceProvider,
)
from mj.tools.system.overview.service import SystemOverviewService
from mj.tools.system.overview.verifier import SystemOverviewVerifier

__all__ = [
    "BaseSystemResourceProvider",
    "CpuMetricUnavailableError",
    "DiskOverview",
    "FakeSystemResourceProvider",
    "HealthClassifier",
    "HealthStatus",
    "HealthThresholds",
    "MemoryMetricUnavailableError",
    "OverviewAction",
    "SystemOverviewArgs",
    "SystemOverviewError",
    "SystemOverviewErrorCode",
    "SystemOverviewResultData",
    "SystemOverviewService",
    "SystemOverviewTimeoutError",
    "SystemOverviewVerifier",
    "WindowsSystemResourceProvider",
    "format_uptime",
]
