"""Data models and Pydantic schemas for Windows Process Monitoring (Phase 2.9)."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ProcessAction(str, Enum):
    """Supported process monitoring actions."""

    LIST = "list"
    TOP_CPU = "top_cpu"
    TOP_MEMORY = "top_memory"
    FIND = "find"
    COUNT = "count"


class ProcessSortBy(str, Enum):
    """Supported process sorting keys."""

    CPU = "cpu"
    MEMORY = "memory"
    NAME = "name"
    PID = "pid"


class ProcessInfo(BaseModel):
    """Normalized record of a single running system process."""

    pid: int = Field(..., description="Process identifier")
    name: str = Field(..., description="Process executable or friendly name")
    exe: str | None = Field(default=None, description="Absolute executable path if accessible")
    username: str | None = Field(default=None, description="Owning user account if accessible")
    cpu_percent: float = Field(default=0.0, ge=0.0, description="CPU utilization percentage [0.0 - 100.0+]")
    memory_bytes: int = Field(default=0, ge=0, description="Resident Set Size / working set memory in bytes")
    memory_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Memory utilization percentage")
    status: str | None = Field(default=None, description="Process execution state (e.g. 'running', 'sleeping')")
    create_time: float | None = Field(default=None, description="Process creation timestamp (epoch seconds)")
    verified: bool = Field(default=True, description="Whether process existence was verified")


class ProcessMonitorResultData(BaseModel):
    """Structured response payload returned by system.process_monitor."""

    action: str = Field(..., description="Action executed ('list', 'top_cpu', 'top_memory', 'find', 'count')")
    query: str | None = Field(default=None, description="Search term or filter applied")
    sort_by: str = Field(default="cpu", description="Sorting field used")
    limit: int = Field(default=20, description="Maximum number of records returned")
    total_processes: int = Field(default=0, ge=0, description="Total active processes observed on host")
    returned_count: int = Field(default=0, ge=0, description="Number of process records in results")
    results: list[ProcessInfo] = Field(default_factory=list, description="List of observed process records")
    count: int | None = Field(default=None, description="Process count value when action is 'count'")
    status: str = Field(default="COMPLETED", description="Execution status ('COMPLETED', 'FAILED')")
    verified: bool = Field(default=True, description="Whether returned records were observed and verified")
    error_code: str | None = Field(default=None, description="Structured error code if failed")
    duration_ms: float = Field(default=0.0, ge=0.0, description="Observation execution time in milliseconds")


class ProcessMonitorArgs(BaseModel):
    """Schema and normalizer for system.process_monitor tool arguments."""

    action: ProcessAction = Field(
        default=ProcessAction.LIST,
        description="Process monitoring action: 'list', 'top_cpu', 'top_memory', 'find', 'count'",
    )
    query: str | None = Field(
        default=None,
        description="Process name or executable substring filter (for 'find' or filtered list)",
    )
    sort_by: ProcessSortBy = Field(
        default=ProcessSortBy.CPU,
        description="Sort field: 'cpu', 'memory', 'name', 'pid'",
    )
    limit: int = Field(
        default=20,
        ge=1,
        le=100,
        description="Maximum process results to return (1 to 100)",
    )
    pid: int | None = Field(
        default=None,
        ge=0,
        description="Optional PID filter to look up a specific process",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_and_normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        # Observed in a real production voice session: Live called this tool with
        # {'executable_name': 'chrome'} for "chrome process dhundo". Without these
        # aliases the name was silently dropped and 'action' fell back to its 'list'
        # default, so the tool listed the top 20 processes by CPU and still reported
        # COMPLETED/verified - a wrong answer presented as a successful one.
        if not data.get("query"):
            for alias in ("executable_name", "process_name", "app_name", "name"):
                if data.get(alias):
                    data["query"] = data[alias]
                    break

        # A named process with no explicit action means "find this one", not "list
        # everything" - the default only makes sense when no name was given at all.
        if not data.get("action") and data.get("query"):
            data["action"] = ProcessAction.FIND.value

        raw_action = data.get("action", "list")
        if hasattr(raw_action, "value"):
            raw_action = raw_action.value
        raw_action = str(raw_action).strip().lower()

        alias_map = {
            "list": ProcessAction.LIST,
            "processes": ProcessAction.LIST,
            "get_processes": ProcessAction.LIST,
            "running": ProcessAction.LIST,
            "top_cpu": ProcessAction.TOP_CPU,
            "cpu": ProcessAction.TOP_CPU,
            "heavy_cpu": ProcessAction.TOP_CPU,
            "top_memory": ProcessAction.TOP_MEMORY,
            "memory": ProcessAction.TOP_MEMORY,
            "ram": ProcessAction.TOP_MEMORY,
            "heavy_ram": ProcessAction.TOP_MEMORY,
            "heavy_memory": ProcessAction.TOP_MEMORY,
            "find": ProcessAction.FIND,
            "search": ProcessAction.FIND,
            "filter": ProcessAction.FIND,
            "lookup": ProcessAction.FIND,
            "count": ProcessAction.COUNT,
            "total": ProcessAction.COUNT,
            "how_many": ProcessAction.COUNT,
        }

        if raw_action not in alias_map:
            raise ValueError(
                f"Invalid process action '{raw_action}'. Allowed actions: 'list', 'top_cpu', 'top_memory', 'find', 'count'."
            )
        action_enum = alias_map[raw_action]
        data["action"] = action_enum.value

        # Normalize sort_by
        raw_sort = data.get("sort_by")
        if raw_sort is not None:
            if hasattr(raw_sort, "value"):
                raw_sort = raw_sort.value
            raw_sort = str(raw_sort).strip().lower()
            sort_map = {
                "cpu": ProcessSortBy.CPU,
                "cpu_percent": ProcessSortBy.CPU,
                "memory": ProcessSortBy.MEMORY,
                "ram": ProcessSortBy.MEMORY,
                "memory_percent": ProcessSortBy.MEMORY,
                "name": ProcessSortBy.NAME,
                "process_name": ProcessSortBy.NAME,
                "pid": ProcessSortBy.PID,
            }
            if raw_sort not in sort_map:
                raise ValueError(
                    f"Invalid sort_by '{raw_sort}'. Allowed values: 'cpu', 'memory', 'name', 'pid'."
                )
            data["sort_by"] = sort_map[raw_sort].value
        else:
            if action_enum == ProcessAction.TOP_MEMORY:
                data["sort_by"] = ProcessSortBy.MEMORY.value
            elif action_enum == ProcessAction.TOP_CPU:
                data["sort_by"] = ProcessSortBy.CPU.value
            else:
                data["sort_by"] = ProcessSortBy.CPU.value

        # Normalize limit
        raw_limit = data.get("limit")
        if raw_limit is not None:
            try:
                lim_int = int(raw_limit)
                if lim_int < 1 or lim_int > 100:
                    raise ValueError(f"Limit must be between 1 and 100 (received {lim_int}).")
                data["limit"] = lim_int
            except (ValueError, TypeError) as err:
                raise ValueError(f"Invalid limit value '{raw_limit}'. Must be integer between 1 and 100.") from err
        else:
            data["limit"] = 20

        # Action-specific defaults / requirements
        if action_enum == ProcessAction.FIND:
            q = data.get("query")
            pid_val = data.get("pid")
            if not q and pid_val is None:
                raise ValueError("Process 'find' action requires either a 'query' string or a 'pid'.")

        return data
