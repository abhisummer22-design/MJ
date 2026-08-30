"""Data models and Pydantic schemas for Windows Task Manager & System Overview (Phase 2.10)."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from mj.domain.common import utc_now
from mj.tools.system.processes.models import ProcessInfo


class OverviewAction(str, Enum):
    """Supported system overview actions."""

    OVERVIEW = "overview"
    CPU = "cpu"
    MEMORY = "memory"
    PROCESS_COUNT = "process_count"
    HEALTH = "health"


class HealthStatus(str, Enum):
    """Deterministic system health status levels."""

    HEALTHY = "HEALTHY"
    MODERATE_LOAD = "MODERATE_LOAD"
    HIGH_LOAD = "HIGH_LOAD"
    CRITICAL_LOAD = "CRITICAL_LOAD"
    UNKNOWN = "UNKNOWN"


class DiskOverview(BaseModel):
    """Safe summary of primary system storage volume."""

    total_bytes: int = Field(..., ge=0, description="Total storage capacity in bytes")
    used_bytes: int = Field(..., ge=0, description="Used storage capacity in bytes")
    free_bytes: int = Field(..., ge=0, description="Free available storage capacity in bytes")
    percent: float = Field(..., ge=0.0, le=100.0, description="Storage utilization percentage")
    mount_point: str = Field(default="C:", description="Primary disk mount path")


class SystemOverviewResultData(BaseModel):
    """Structured response payload returned by system.system_overview."""

    action: str = Field(..., description="Overview action executed ('overview', 'cpu', 'memory', 'process_count', 'health')")
    cpu_percent: float = Field(..., ge=0.0, le=100.0, description="Total system CPU utilization percentage")
    cpu_cores_logical: int = Field(default=1, ge=1, description="Logical CPU thread count")
    cpu_cores_physical: int | None = Field(default=None, description="Physical CPU core count")
    memory_percent: float = Field(..., ge=0.0, le=100.0, description="System RAM utilization percentage")
    memory_total_bytes: int = Field(..., ge=0, description="Total installed RAM in bytes")
    memory_used_bytes: int = Field(..., ge=0, description="Currently utilized RAM in bytes")
    memory_available_bytes: int = Field(..., ge=0, description="Currently available RAM in bytes")
    process_count: int = Field(..., ge=0, description="Total active processes running on host")
    uptime_seconds: float | None = Field(default=None, description="Host system uptime in seconds")
    uptime_formatted: str | None = Field(default=None, description="Human-readable uptime representation")
    health_status: HealthStatus = Field(default=HealthStatus.HEALTHY, description="Evaluated system health status")
    health_reasons: list[str] = Field(default_factory=list, description="Reasoning factors behind the health classification")
    disk: DiskOverview | None = Field(default=None, description="Primary disk metrics if requested")
    top_cpu_processes: list[ProcessInfo] = Field(default_factory=list, description="Top CPU consuming processes")
    top_memory_processes: list[ProcessInfo] = Field(default_factory=list, description="Top RAM consuming processes")
    running_applications: list[str] = Field(default_factory=list, description="Identified active running applications")
    timestamp: str = Field(default_factory=lambda: utc_now().isoformat(), description="Snapshot ISO-8601 timestamp")
    status: str = Field(default="COMPLETED", description="Execution status ('COMPLETED', 'FAILED')")
    verified: bool = Field(default=True, description="Whether snapshot metrics were validated")
    error_code: str | None = Field(default=None, description="Structured error code if failed")
    duration_ms: float = Field(default=0.0, ge=0.0, description="Execution duration in milliseconds")


class SystemOverviewArgs(BaseModel):
    """Schema and normalizer for system.system_overview tool arguments."""

    action: OverviewAction = Field(
        default=OverviewAction.OVERVIEW,
        description="Overview action: 'overview', 'cpu', 'memory', 'process_count', 'health'",
    )
    top_process_limit: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum top processes to return per resource category (1 to 50)",
    )
    include_processes: bool = Field(
        default=True,
        description="Whether to include top CPU and top memory process lists",
    )
    include_disk: bool = Field(
        default=False,
        description="Whether to query and include primary system drive storage metrics",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_and_normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        raw_action = data.get("action", "overview")
        if hasattr(raw_action, "value"):
            raw_action = raw_action.value
        raw_action = str(raw_action).strip().lower()

        alias_map = {
            "overview": OverviewAction.OVERVIEW,
            "system_overview": OverviewAction.OVERVIEW,
            "status": OverviewAction.OVERVIEW,
            "summary": OverviewAction.OVERVIEW,
            "task_manager": OverviewAction.OVERVIEW,
            "all": OverviewAction.OVERVIEW,
            "cpu": OverviewAction.CPU,
            "cpu_usage": OverviewAction.CPU,
            "memory": OverviewAction.MEMORY,
            "ram": OverviewAction.MEMORY,
            "ram_usage": OverviewAction.MEMORY,
            "process_count": OverviewAction.PROCESS_COUNT,
            "processes_count": OverviewAction.PROCESS_COUNT,
            "count": OverviewAction.PROCESS_COUNT,
            "health": OverviewAction.HEALTH,
            "load": OverviewAction.HEALTH,
            "system_health": OverviewAction.HEALTH,
        }

        if raw_action not in alias_map:
            raise ValueError(
                f"Invalid overview action '{raw_action}'. Allowed: 'overview', 'cpu', 'memory', 'process_count', 'health'."
            )
        data["action"] = alias_map[raw_action].value

        raw_limit = data.get("top_process_limit")
        if raw_limit is not None:
            try:
                lim_int = int(raw_limit)
                if lim_int < 1 or lim_int > 50:
                    raise ValueError(f"top_process_limit must be between 1 and 50 (got {lim_int}).")
                data["top_process_limit"] = lim_int
            except (ValueError, TypeError) as err:
                raise ValueError(f"Invalid top_process_limit '{raw_limit}'. Must be integer 1 - 50.") from err
        else:
            data["top_process_limit"] = 10

        return data
