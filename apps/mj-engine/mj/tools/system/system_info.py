"""Read-only GetSystemInfoTool implementation."""

import os
import platform
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool


class GetSystemInfoArgs(BaseModel):
    """Schema for system.get_system_info arguments."""

    include_hardware: bool = Field(default=True, description="Whether to include CPU count and architecture")


class GetSystemInfoTool(BaseTool):
    """Retrieves safe, non-sensitive system environment metrics."""

    name = "system.get_system_info"
    description = "Read local host operating system, CPU, and platform information"
    risk_level = RiskLevel.LOW
    side_effect = SideEffectType.READ_ONLY
    args_schema = GetSystemInfoArgs
    default_timeout_seconds = 5.0

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Fetch and return safe system metrics."""
        return {
            "os": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "cpu_cores": os.cpu_count() or 1,
            "python_version": platform.python_version(),
            "status": "online",
        }
