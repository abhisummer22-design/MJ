"""Abstract base class and contract for all executable tools."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from mj.domain.enums import RiskLevel, SideEffectType

if TYPE_CHECKING:
    from mj.execution.models import ExecutionContext


class BaseTool(ABC):
    """Abstract base class for controlled, schema-validated system tools."""

    name: str
    description: str
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.NO_SIDE_EFFECT
    args_schema: type[BaseModel]
    default_timeout_seconds: float = 30.0

    @abstractmethod
    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> Any:
        """Execute the tool operation and return the raw payload result.

        Args:
            context: Execution context containing task, step, and session identifiers.
            arguments: Validated dictionary conforming to args_schema.
            dry_run: If True, validate and return intended action without side-effects.

        Returns:
            JSON-serializable execution result payload.
        """
