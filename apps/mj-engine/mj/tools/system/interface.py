"""Generic system tool contract connecting MJ tool dispatcher to system adapters."""

import asyncio
from typing import Any

from pydantic import BaseModel

from mj.core.logging import get_logger
from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.errors import (
    SystemOperationFailedError,
    SystemOperationTimeoutError,
    SystemToolError,
)
from mj.tools.system.models import SystemToolResult
from mj.tools.system.verification import BaseSystemVerifier, SystemVerifier

logger = get_logger("mj.tools.system.interface")


class BaseSystemTool(BaseTool):
    """Abstract base class for all system-level tools delegating to platform adapters."""

    name: str
    description: str
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.NO_SIDE_EFFECT
    args_schema: type[BaseModel]
    default_timeout_seconds: float = 30.0

    def __init__(
        self,
        adapter: BaseSystemAdapter | None = None,
        verifier: SystemVerifier | None = None,
    ) -> None:
        self.adapter = adapter or WindowsAdapter()
        self.verifier = verifier or BaseSystemVerifier()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute system operation with timeout enforcement and structured error mapping."""
        logger.info(
            "Executing system tool '%s' on platform '%s' (task_id=%s, dry_run=%s)",
            self.name,
            self.adapter.get_platform(),
            context.task_id,
            dry_run,
        )

        try:
            # Wrap execution inside configured timeout boundary
            result: SystemToolResult = await asyncio.wait_for(
                self._execute_system_action(context, arguments, dry_run),
                timeout=self.default_timeout_seconds,
            )
            return result.model_dump()
        except TimeoutError as err:
            logger.warning("System tool '%s' timed out after %.1fs", self.name, self.default_timeout_seconds)
            raise SystemOperationTimeoutError(
                f"Tool '{self.name}' timed out after {self.default_timeout_seconds}s",
                tool_name=self.name,
            ) from err
        except SystemToolError:
            raise
        except Exception as err:
            logger.exception("Unexpected failure in system tool '%s'", self.name)
            raise SystemOperationFailedError(
                f"System tool '{self.name}' failed: {err}",
                tool_name=self.name,
            ) from err

    async def _execute_system_action(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool,
    ) -> SystemToolResult:
        """Subclasses or specific tools implement their adapter delegation here."""
        return SystemToolResult(
            success=True,
            status="COMPLETED",
            data={"tool": self.name, "dry_run": dry_run},
            verification_status="NOT_REQUIRED",
        )
