"""ActionOrchestrator coordinating step execution, permission enforcement, and result normalization."""

import time
from typing import TYPE_CHECKING, Any

from mj.domain.common import DomainError, utc_now
from mj.domain.enums import TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolResult
from mj.execution.dispatcher import ToolDispatcher
from mj.execution.errors import (
    ExecutionCancelledError,
    ToolArgumentInvalidError,
    ToolNotFoundError,
    ToolTimeoutError,
)
from mj.execution.events import (
    ToolExecutionCompletedEvent,
    ToolExecutionStartedEvent,
    emit_execution_event,
)
from mj.execution.models import ExecutionContext
from mj.security.models import PermissionDecision, PermissionDecisionType

if TYPE_CHECKING:
    from mj.security.evaluator import PermissionEngine


class ActionOrchestrator:
    """Coordinates controlled tool execution for approved TaskStep actions."""

    def __init__(
        self,
        dispatcher: ToolDispatcher | None = None,
        permission_engine: Any | None = None,
        registry: Any | None = None,
    ) -> None:
        if registry is None:
            from mj.tools.registry import get_default_tool_registry

            self.registry = get_default_tool_registry()
        else:
            self.registry = registry
        self.dispatcher = dispatcher or ToolDispatcher(registry=self.registry)
        if permission_engine is None:
            from mj.security.evaluator import PermissionEngine

            self.permission_engine = PermissionEngine()
        else:
            self.permission_engine = permission_engine
        self._active_step_locks: set[str] = set()

    async def execute_step(
        self,
        step: TaskStep,
        permission_decision: PermissionDecision,
        context: ExecutionContext | None = None,
        task: Task | None = None,
        dry_run: bool = False,
        timeout_override: float | None = None,
    ) -> ToolResult:
        """Execute a single approved TaskStep in a controlled, auditable pipeline.

        Args:
            step: The atomic TaskStep containing tool_call.
            permission_decision: Evaluated authorization from PermissionEngine.
            context: Runtime context containing session and request info.
            task: Optional parent Task.
            dry_run: If True, validate parameters and plan without making side effects.
            timeout_override: Custom execution timeout in seconds.

        Returns:
            Normalized ToolResult marked with verification_status=PENDING on success.
        """
        tool_call = step.tool_call
        if tool_call is None:
            return ToolResult(
                call_id=f"call_missing_{step.step_id}",
                tool_name="unknown",
                status=ToolStatus.FAILED,
                success=False,
                error=DomainError(code="STEP_NO_TOOL_CALL", message="TaskStep contains no tool_call specification."),
                verification_status=VerificationStatus.NOT_REQUIRED,
                completed_at=utc_now(),
            )

        # 1. Concurrency Lock: Prevent duplicate concurrent execution of the same step
        lock_key = f"{step.task_id}:{step.step_id}"
        if lock_key in self._active_step_locks:
            return ToolResult(
                call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                status=ToolStatus.DENIED,
                success=False,
                error=DomainError(
                    code="DUPLICATE_EXECUTION",
                    message=f"Step '{step.step_id}' is already executing concurrently.",
                ),
                verification_status=VerificationStatus.NOT_REQUIRED,
                completed_at=utc_now(),
            )

        # 2. Permission Gate: Reject if not explicitly ALLOW
        if permission_decision.decision != PermissionDecisionType.ALLOW:
            return ToolResult(
                call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                status=ToolStatus.DENIED,
                success=False,
                error=DomainError(
                    code=permission_decision.decision.value,
                    message=f"Permission rejected: {permission_decision.reason}",
                    details={"policy_id": permission_decision.policy_id},
                ),
                verification_status=VerificationStatus.NOT_REQUIRED,
                completed_at=utc_now(),
            )

        # 3. Setup Runtime Context
        exec_ctx = context or ExecutionContext(
            task_id=step.task_id,
            step_id=step.step_id,
        )
        if permission_decision.confirmation_id:
            exec_ctx.confirmation_id = permission_decision.confirmation_id
            exec_ctx.overwrite_authorized = True


        self._active_step_locks.add(lock_key)
        start_wall_time = utc_now()
        start_perf = time.perf_counter()

        # 4. Mark TaskStep as RUNNING
        step.status = TaskStepStatus.RUNNING
        step.started_at = start_wall_time

        # Emit Progress Event
        await emit_execution_event(
            ToolExecutionStartedEvent(
                task_id=step.task_id,
                step_id=step.step_id,
                call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                arguments_summary=tool_call.arguments,
            ).model_dump()
        )

        try:
            # 5. Dispatch Tool Execution
            raw_data = await self.dispatcher.dispatch(
                tool_call=tool_call,
                context=exec_ctx,
                timeout_override=timeout_override,
                dry_run=dry_run,
            )

            duration_ms = (time.perf_counter() - start_perf) * 1000

            # 6. Construct Successful ToolResult (Verification Status = PENDING)
            result = ToolResult(
                call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                status=ToolStatus.SUCCESS,
                success=True,
                data=raw_data,
                verification_status=VerificationStatus.PENDING,  # Handoff to Step 1.13
                started_at=start_wall_time,
                completed_at=utc_now(),
                duration_ms=round(duration_ms, 2),
            )

            step.tool_result = result

            await emit_execution_event(
                ToolExecutionCompletedEvent(
                    task_id=step.task_id,
                    step_id=step.step_id,
                    call_id=tool_call.call_id,
                    tool_name=tool_call.tool_name,
                    success=True,
                    status=result.status.value,
                    verification_status=result.verification_status.value,
                    duration_ms=result.duration_ms,
                ).model_dump()
            )
            return result

        except ToolNotFoundError as err:
            return self._handle_failure(
                step, tool_call, ToolStatus.FAILED, err.code, err.message, start_wall_time, start_perf
            )

        except ToolArgumentInvalidError as err:
            return self._handle_failure(
                step, tool_call, ToolStatus.FAILED, err.code, err.message, start_wall_time, start_perf
            )

        except ToolTimeoutError as err:
            return self._handle_failure(
                step, tool_call, ToolStatus.TIMEOUT, err.code, err.message, start_wall_time, start_perf
            )

        except ExecutionCancelledError as err:
            return self._handle_failure(
                step, tool_call, ToolStatus.CANCELLED, err.code, err.message, start_wall_time, start_perf
            )

        except Exception as err:  # noqa: BLE001
            return self._handle_failure(
                step, tool_call, ToolStatus.FAILED, "TOOL_EXECUTION_FAILED", str(err), start_wall_time, start_perf
            )

        finally:
            self._active_step_locks.discard(lock_key)

    def _handle_failure(
        self,
        step: TaskStep,
        tool_call: Any,
        status: ToolStatus,
        error_code: str,
        error_message: str,
        start_wall_time: Any,
        start_perf: float,
    ) -> ToolResult:
        """Construct normalized failure ToolResult and record on TaskStep."""
        duration_ms = (time.perf_counter() - start_perf) * 1000
        step.status = TaskStepStatus.FAILED if status != ToolStatus.CANCELLED else TaskStepStatus.CANCELLED

        result = ToolResult(
            call_id=tool_call.call_id,
            tool_name=tool_call.tool_name,
            status=status,
            success=False,
            error=DomainError(code=error_code, message=error_message),
            verification_status=VerificationStatus.NOT_REQUIRED,
            started_at=start_wall_time,
            completed_at=utc_now(),
            duration_ms=round(duration_ms, 2),
        )
        step.tool_result = result
        return result
