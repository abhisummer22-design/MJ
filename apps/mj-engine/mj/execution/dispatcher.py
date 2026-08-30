"""ToolDispatcher resolving tools, validating schemas, and dispatching execution."""

import asyncio
from typing import Any

from pydantic import ValidationError

from mj.domain.tool import ToolCall
from mj.execution.errors import (
    ExecutionCancelledError,
    ToolArgumentInvalidError,
    ToolNotFoundError,
    ToolTimeoutError,
)
from mj.execution.models import ExecutionContext


class ToolDispatcher:
    """Dispatches tool execution requests to registered tools with strict argument validation and timeout."""

    def __init__(self, registry: Any | None = None) -> None:
        if registry is None:
            from mj.tools.registry import get_default_tool_registry

            self.registry = get_default_tool_registry()
        else:
            self.registry = registry

    async def dispatch(
        self,
        tool_call: ToolCall,
        context: ExecutionContext,
        timeout_override: float | None = None,
        dry_run: bool = False,
    ) -> Any:
        """Resolve registered tool, validate arguments, and execute with timeout.

        Args:
            tool_call: Structured tool invocation specification.
            context: Execution runtime context.
            timeout_override: Optional custom timeout in seconds.
            dry_run: If True, validate and return plan without executing side-effects.

        Returns:
            Raw tool result payload.

        Raises:
            ToolNotFoundError: If tool is not registered.
            ToolArgumentInvalidError: If arguments violate tool schema.
            ToolTimeoutError: If execution exceeds timeout limit.
            ExecutionCancelledError: If task was cancelled during execution.
        """
        tool = self.registry.get(tool_call.tool_name)
        if tool is None:
            raise ToolNotFoundError(tool_call.tool_name)

        # 1. Validate arguments strictly against tool schema
        try:
            validated_model = tool.args_schema.model_validate(tool_call.arguments)
            validated_args = validated_model.model_dump()
        except ValidationError as val_err:
            raise ToolArgumentInvalidError(
                tool.name,
                f"Validation failed: {val_err}",
                errors=val_err.errors(),
            ) from val_err

        # 2. Bound execution with timeout
        timeout = timeout_override or tool.default_timeout_seconds
        try:
            return await asyncio.wait_for(
                tool.execute(context, validated_args, dry_run=dry_run),
                timeout=timeout,
            )
        except TimeoutError as timeout_err:
            raise ToolTimeoutError(tool.name, timeout) from timeout_err
        except asyncio.CancelledError as cancel_err:
            raise ExecutionCancelledError(tool.name) from cancel_err
