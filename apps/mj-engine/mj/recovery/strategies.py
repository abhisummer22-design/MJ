"""Recovery Strategy Registry and concrete Self-Healing Strategy implementations (Phase 2.14)."""

import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any

from mj.domain.common import DomainError, utc_now
from mj.domain.enums import RiskLevel, TaskStepStatus, ToolStatus, VerificationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery.diagnosis import DiagnosisEngine
from mj.recovery.models import (
    DiagnosisResult,
    FailureClass,
    RecoveryAttempt,
    RecoveryResult,
    RecoveryStatus,
    RecoveryStrategy,
)
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
)
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.verification.engine import VerificationEngine
from mj.verification.models import EvaluatedResult, EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver


class RecoveryContext:
    """Rich execution context provided to recovery strategies."""

    def __init__(
        self,
        recovery_id: str,
        step: TaskStep,
        diagnosis: DiagnosisResult,
        attempt: int = 1,
        max_attempts: int = 3,
        orchestrator: ActionOrchestrator | None = None,
        permission_engine: PermissionEngine | None = None,
        verification_engine: VerificationEngine | None = None,
        observer: SystemObserver | None = None,
        tool_registry: ToolRegistry | None = None,
        exec_context: ExecutionContext | None = None,
        cancellation_event: asyncio.Event | None = None,
        alternative_tool: str | None = None,
        alternative_arguments: dict[str, Any] | None = None,
    ) -> None:
        self.recovery_id = recovery_id
        self.step = step
        self.diagnosis = diagnosis
        self.attempt = attempt
        self.max_attempts = max_attempts
        self.orchestrator = orchestrator
        self.permission_engine = permission_engine or PermissionEngine()
        self.verification_engine = verification_engine or VerificationEngine()
        self.observer = observer or SystemObserver()
        self.tool_registry = tool_registry or get_default_tool_registry()
        self.exec_context = exec_context or ExecutionContext(task_id=step.task_id, step_id=step.step_id)
        self.cancellation_event = cancellation_event
        self.alternative_tool = alternative_tool
        self.alternative_arguments = alternative_arguments or {}


class BaseRecoveryStrategy(ABC):
    """Abstract protocol for all registered recovery strategy implementations."""

    name: RecoveryStrategy

    @abstractmethod
    async def can_recover(self, context: RecoveryContext) -> bool:
        """Determine if this strategy can handle the given recovery context."""
        ...

    @abstractmethod
    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        """Execute the bounded, guarded recovery action and verify outcomes."""
        ...


class ReobserveRecoveryStrategy(BaseRecoveryStrategy):
    """Re-observes system state when verification was delayed or state convergence was slow."""

    name = RecoveryStrategy.REOBSERVE

    async def can_recover(self, context: RecoveryContext) -> bool:
        return context.diagnosis.failure_class in {
            FailureClass.STATE_NOT_READY,
            FailureClass.VERIFICATION_NOT_CONVERGED,
            FailureClass.VERIFICATION_FAILED,
            FailureClass.TIMEOUT,
        }

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step

        # Small async bounded pause to allow UI / OS state convergence
        await asyncio.sleep(0.15)

        # Check cancellation
        if context.cancellation_event and context.cancellation_event.is_set():
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.CANCELLED,
                success=False,
                recovered=False,
                reason="Recovery cancelled by user.",
                duration_ms=(time.perf_counter() - start_time) * 1000,
            )

        # Post-Condition Re-Observation via VerificationEngine
        evaluated = await context.verification_engine.verify_step(step, timeout_seconds=3.0)
        duration_ms = (time.perf_counter() - start_time) * 1000

        if evaluated.outcome == EvaluationOutcome.SUCCESS:
            step.status = TaskStepStatus.COMPLETED
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERED,
                success=True,
                recovered=True,
                attempt_number=context.attempt,
                reason="Post-condition re-observation succeeded after convergence delay.",
                verification_status=VerificationStatus.VERIFIED,
                duration_ms=duration_ms,
                evaluated_result=evaluated,
            )

        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.RECOVERY_FAILED,
            success=False,
            recovered=False,
            attempt_number=context.attempt,
            reason=f"Post-condition re-observation failed: {evaluated.summary}",
            retryable=True,
            verification_status=evaluated.verification.status if evaluated.verification else VerificationStatus.FAILED,
            duration_ms=duration_ms,
            evaluated_result=evaluated,
        )


class RefreshStateRecoveryStrategy(BaseRecoveryStrategy):
    """Refreshes stale system telemetry snapshots (e.g. system overview, process monitor)."""

    name = RecoveryStrategy.REFRESH_STATE

    async def can_recover(self, context: RecoveryContext) -> bool:
        tool_name = context.step.tool_call.tool_name if context.step.tool_call else ""
        return tool_name in {"system.system_overview", "system.process_monitor"}

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step

        if not context.orchestrator:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                reason="Orchestrator unavailable for telemetry refresh.",
            )

        # Fresh execution to refresh telemetry snapshot
        perm_input = PermissionEvaluationInput(
            tool_name=step.tool_call.tool_name if step.tool_call else "",
            target="system_telemetry",
            action_arguments=step.tool_call.arguments if step.tool_call else {},
            task_id=step.task_id,
            step_id=step.step_id,
        )
        perm_decision = context.permission_engine.evaluate(perm_input)

        await context.orchestrator.execute_step(
            step=step,
            permission_decision=perm_decision,
            context=context.exec_context,
        )

        evaluated = await context.verification_engine.verify_step(step)
        duration_ms = (time.perf_counter() - start_time) * 1000

        if evaluated.outcome == EvaluationOutcome.SUCCESS:
            step.status = TaskStepStatus.COMPLETED
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERED,
                success=True,
                recovered=True,
                attempt_number=context.attempt,
                reason="System telemetry state refreshed and verified successfully.",
                verification_status=VerificationStatus.VERIFIED,
                duration_ms=duration_ms,
                evaluated_result=evaluated,
            )

        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.RECOVERY_FAILED,
            success=False,
            recovered=False,
            attempt_number=context.attempt,
            reason=f"State refresh failed: {evaluated.summary}",
            retryable=False,
            duration_ms=duration_ms,
            evaluated_result=evaluated,
        )


class ReResolveTargetRecoveryStrategy(BaseRecoveryStrategy):
    """Re-discovers and re-resolves stale window handles or process targets."""

    name = RecoveryStrategy.RE_RESOLVE_TARGET

    async def can_recover(self, context: RecoveryContext) -> bool:
        tool_name = context.step.tool_call.tool_name if context.step.tool_call else ""
        return tool_name in {"system.window_control", "system.open_application"}

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step
        tool_call = step.tool_call

        if not tool_call or not context.orchestrator:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                reason="Invalid tool call or missing orchestrator.",
            )

        # 1. Window Target Re-resolution
        if tool_call.tool_name == "system.window_control":
            target_query = tool_call.arguments.get("target") or tool_call.arguments.get("title") or "active"
            action = tool_call.arguments.get("action", "focus")

            try:
                from mj.tools.system.windows.service import WindowsWindowService

                win_service = WindowsWindowService()
                target_win, matches = await win_service.find_window(target=target_query)

                if target_win and target_win.hwnd:
                    # Update tool arguments with fresh HWND and verified title
                    step.tool_call = ToolCall(
                        call_id=f"call_reresolved_{step.step_id}_{context.attempt}",
                        tool_name=tool_call.tool_name,
                        arguments={
                            "action": action,
                            "target": target_win.title,
                            "hwnd": target_win.hwnd,
                        },
                        task_id=step.task_id,
                        step_id=step.step_id,
                    )

                    # Re-evaluate permission for the updated target
                    perm_input = PermissionEvaluationInput(
                        tool_name=step.tool_call.tool_name,
                        target=str(target_win.title),
                        action_arguments=step.tool_call.arguments,
                        task_id=step.task_id,
                        step_id=step.step_id,
                    )
                    perm_decision = context.permission_engine.evaluate(perm_input)

                    await context.orchestrator.execute_step(
                        step=step,
                        permission_decision=perm_decision,
                        context=context.exec_context,
                    )

                    evaluated = await context.verification_engine.verify_step(step)
                    duration_ms = (time.perf_counter() - start_time) * 1000

                    if evaluated.outcome == EvaluationOutcome.SUCCESS:
                        step.status = TaskStepStatus.COMPLETED
                        return RecoveryResult(
                            recovery_id=context.recovery_id,
                            strategy=self.name,
                            status=RecoveryStatus.RECOVERED,
                            success=True,
                            recovered=True,
                            attempt_number=context.attempt,
                            reason=f"Target window re-resolved to '{target_win.title}' (HWND {target_win.hwnd}) and verified.",
                            verification_status=VerificationStatus.VERIFIED,
                            duration_ms=duration_ms,
                            evaluated_result=evaluated,
                        )
            except Exception as err:  # noqa: BLE001
                return RecoveryResult(
                    recovery_id=context.recovery_id,
                    strategy=self.name,
                    status=RecoveryStatus.ESCALATED,
                    success=False,
                    recovered=False,
                    requires_user=True,
                    reason=f"Window re-resolution failed: {err}. User clarification needed.",
                    duration_ms=(time.perf_counter() - start_time) * 1000,
                )

        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.ESCALATED,
            success=False,
            recovered=False,
            requires_user=True,
            reason="Target could not be unambiguously re-resolved; user action required.",
            duration_ms=(time.perf_counter() - start_time) * 1000,
        )


class BoundedRetryRecoveryStrategy(BaseRecoveryStrategy):
    """Executes a bounded re-attempt for safe, idempotent tools or transient failures."""

    name = RecoveryStrategy.BOUNDED_RETRY

    async def can_recover(self, context: RecoveryContext) -> bool:
        # Check idempotency
        tool_name = context.step.tool_call.tool_name if context.step.tool_call else ""
        args = context.step.tool_call.arguments if context.step.tool_call else {}
        diag = DiagnosisEngine(registry=context.tool_registry)
        return diag.is_action_idempotent(tool_name, args)

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step

        if not context.orchestrator or not step.tool_call:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                reason="Orchestrator or tool call missing for bounded retry.",
            )

        # Idempotency double-check guard
        diag = DiagnosisEngine(registry=context.tool_registry)
        if not diag.is_action_idempotent(step.tool_call.tool_name, step.tool_call.arguments):
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                requires_user=True,
                reason=f"Tool '{step.tool_call.tool_name}' is non-idempotent; blind retry forbidden.",
            )

        # Re-evaluate Permission (Every retry must be re-authorized)
        perm_input = PermissionEvaluationInput(
            tool_name=step.tool_call.tool_name,
            target=str(
                step.tool_call.arguments.get("path")
                or step.tool_call.arguments.get("application")
                or step.tool_call.arguments.get("target")
                or ""
            ),
            action_arguments=step.tool_call.arguments,
            task_id=step.task_id,
            step_id=step.step_id,
        )
        perm_decision = context.permission_engine.evaluate(perm_input)

        if perm_decision.decision != PermissionDecisionType.ALLOW:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_ABORTED,
                success=False,
                recovered=False,
                reason=f"Permission denied on retry: {perm_decision.reason}",
            )

        # Execute through ActionOrchestrator
        await context.orchestrator.execute_step(
            step=step,
            permission_decision=perm_decision,
            context=context.exec_context,
        )

        # Verify through VerificationEngine
        evaluated = await context.verification_engine.verify_step(step)
        duration_ms = (time.perf_counter() - start_time) * 1000

        if evaluated.outcome == EvaluationOutcome.SUCCESS:
            step.status = TaskStepStatus.COMPLETED
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERED,
                success=True,
                recovered=True,
                attempt_number=context.attempt,
                reason=f"Bounded retry succeeded on attempt {context.attempt}.",
                verification_status=VerificationStatus.VERIFIED,
                duration_ms=duration_ms,
                evaluated_result=evaluated,
            )

        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.RECOVERY_FAILED,
            success=False,
            recovered=False,
            attempt_number=context.attempt,
            retryable=context.attempt < context.max_attempts,
            reason=f"Bounded retry failed: {evaluated.summary}",
            verification_status=evaluated.verification.status if evaluated.verification else VerificationStatus.FAILED,
            duration_ms=duration_ms,
            evaluated_result=evaluated,
        )


class FileInspectionRecoveryStrategy(BaseRecoveryStrategy):
    """Inspects filesystem state before deciding recovery, preventing blind delete/mutation retries."""

    name = RecoveryStrategy.FILE_INSPECTION

    async def can_recover(self, context: RecoveryContext) -> bool:
        tool_name = context.step.tool_call.tool_name if context.step.tool_call else ""
        return tool_name == "system.file_operations"

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step
        tool_call = step.tool_call

        if not tool_call:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                reason="Missing tool call specification.",
            )

        operation = str(tool_call.arguments.get("operation", "")).lower()
        source = str(tool_call.arguments.get("source", ""))
        destination = str(tool_call.arguments.get("destination", "")) if tool_call.arguments.get("destination") else None

        obs_src = context.observer.observe_filesystem(source)
        src_exists = obs_src.data.get("exists", False)

        dest_exists = False
        if destination:
            obs_dest = context.observer.observe_filesystem(destination)
            dest_exists = obs_dest.data.get("exists", False)

        duration_ms = (time.perf_counter() - start_time) * 1000

        # 1. Inspect Delete Outcome
        if operation == "delete":
            if not src_exists:
                # Target is gone -> Desired state achieved!
                step.status = TaskStepStatus.COMPLETED
                step.tool_result = ToolResult(
                    call_id=tool_call.call_id,
                    tool_name=tool_call.tool_name,
                    status=ToolStatus.SUCCESS,
                    success=True,
                    data={"operation": "delete", "source": source, "deleted": True},
                    verification_status=VerificationStatus.VERIFIED,
                    completed_at=utc_now(),
                )
                return RecoveryResult(
                    recovery_id=context.recovery_id,
                    strategy=self.name,
                    status=RecoveryStatus.RECOVERED,
                    success=True,
                    recovered=True,
                    attempt_number=context.attempt,
                    reason=f"File inspection verified target '{source}' was successfully removed.",
                    verification_status=VerificationStatus.VERIFIED,
                    duration_ms=duration_ms,
                )
            # Source still exists -> NEVER blindly delete again! Escalate safely.
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.ESCALATED,
                success=False,
                recovered=False,
                requires_user=True,
                reason=f"Target '{source}' still exists after delete; automatic repeat prohibited for safety.",
                duration_ms=duration_ms,
            )

        # 2. Inspect Move / Rename Outcome
        if operation in {"move", "rename"} and destination:
            if dest_exists and not src_exists:
                # Target moved to destination -> Succeeded!
                step.status = TaskStepStatus.COMPLETED
                step.tool_result = ToolResult(
                    call_id=tool_call.call_id,
                    tool_name=tool_call.tool_name,
                    status=ToolStatus.SUCCESS,
                    success=True,
                    data={"operation": operation, "source": source, "destination": destination, "success": True},
                    verification_status=VerificationStatus.VERIFIED,
                    completed_at=utc_now(),
                )
                return RecoveryResult(
                    recovery_id=context.recovery_id,
                    strategy=self.name,
                    status=RecoveryStatus.RECOVERED,
                    success=True,
                    recovered=True,
                    attempt_number=context.attempt,
                    reason=f"File inspection verified '{source}' was successfully {operation}d to '{destination}'.",
                    verification_status=VerificationStatus.VERIFIED,
                    duration_ms=duration_ms,
                )

        # 3. Inspect Copy Outcome
        if operation == "copy" and destination and dest_exists:
            step.status = TaskStepStatus.COMPLETED
            step.tool_result = ToolResult(
                call_id=tool_call.call_id,
                tool_name=tool_call.tool_name,
                status=ToolStatus.SUCCESS,
                success=True,
                data={"operation": "copy", "source": source, "destination": destination, "success": True},
                verification_status=VerificationStatus.VERIFIED,
                completed_at=utc_now(),
            )
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERED,
                success=True,
                recovered=True,
                attempt_number=context.attempt,
                reason=f"File inspection verified destination '{destination}' exists.",
                verification_status=VerificationStatus.VERIFIED,
                duration_ms=duration_ms,
            )

        # 4. Uncertain State -> Escalate to User (No blind mutation)
        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.ESCALATED,
            success=False,
            recovered=False,
            requires_user=True,
            reason=f"Filesystem inspection found uncertain state for {operation} ('{source}' -> '{destination}'). User clarification required.",
            duration_ms=duration_ms,
        )


class AlternativeToolRecoveryStrategy(BaseRecoveryStrategy):
    """Switches to an approved alternative registered tool when primary tool is missing."""

    name = RecoveryStrategy.ALTERNATIVE

    async def can_recover(self, context: RecoveryContext) -> bool:
        return bool(context.alternative_tool and context.tool_registry.has(context.alternative_tool))

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        start_time = time.perf_counter()
        step = context.step

        if not context.alternative_tool or not context.orchestrator:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_FAILED,
                success=False,
                recovered=False,
                reason="Alternative tool not specified or orchestrator missing.",
            )

        # Swap tool call to alternative tool
        step.tool_call = ToolCall(
            call_id=f"call_alt_{step.step_id}_{context.attempt}",
            tool_name=context.alternative_tool,
            arguments=context.alternative_arguments or (step.tool_call.arguments if step.tool_call else {}),
            task_id=step.task_id,
            step_id=step.step_id,
        )

        perm_input = PermissionEvaluationInput(
            tool_name=context.alternative_tool,
            target=str(step.tool_call.arguments.get("path") or step.tool_call.arguments.get("application") or ""),
            action_arguments=step.tool_call.arguments,
            task_id=step.task_id,
            step_id=step.step_id,
        )
        perm_decision = context.permission_engine.evaluate(perm_input)

        if perm_decision.decision != PermissionDecisionType.ALLOW:
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERY_ABORTED,
                success=False,
                recovered=False,
                reason=f"Permission denied for alternative tool '{context.alternative_tool}'.",
            )

        await context.orchestrator.execute_step(
            step=step,
            permission_decision=perm_decision,
            context=context.exec_context,
        )

        evaluated = await context.verification_engine.verify_step(step)
        duration_ms = (time.perf_counter() - start_time) * 1000

        if evaluated.outcome == EvaluationOutcome.SUCCESS:
            step.status = TaskStepStatus.COMPLETED
            return RecoveryResult(
                recovery_id=context.recovery_id,
                strategy=self.name,
                status=RecoveryStatus.RECOVERED,
                success=True,
                recovered=True,
                attempt_number=context.attempt,
                reason=f"Successfully executed alternative tool '{context.alternative_tool}'.",
                verification_status=VerificationStatus.VERIFIED,
                duration_ms=duration_ms,
                evaluated_result=evaluated,
            )

        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.RECOVERY_FAILED,
            success=False,
            recovered=False,
            reason=f"Alternative tool '{context.alternative_tool}' failed: {evaluated.summary}",
            duration_ms=duration_ms,
            evaluated_result=evaluated,
        )


class AskUserRecoveryStrategy(BaseRecoveryStrategy):
    """Escalates cleanly to the user when automatic recovery is unsafe, ambiguous, or impossible."""

    name = RecoveryStrategy.ASK_USER

    async def can_recover(self, context: RecoveryContext) -> bool:
        return True

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.ESCALATED,
            success=False,
            recovered=False,
            requires_user=True,
            reason=context.diagnosis.reason or "User clarification or manual intervention required.",
        )


class AbortRecoveryStrategy(BaseRecoveryStrategy):
    """Safe termination for permission denials, security blocks, or cancelled operations."""

    name = RecoveryStrategy.ABORT

    async def can_recover(self, context: RecoveryContext) -> bool:
        return True

    async def recover(self, context: RecoveryContext) -> RecoveryResult:
        return RecoveryResult(
            recovery_id=context.recovery_id,
            strategy=self.name,
            status=RecoveryStatus.RECOVERY_ABORTED,
            success=False,
            recovered=False,
            requires_user=False,
            reason=context.diagnosis.reason or "Operation safely aborted.",
        )


class RecoveryStrategyRegistry:
    """Registry maintaining and selecting recovery strategy implementations."""

    def __init__(self) -> None:
        self._strategies: dict[RecoveryStrategy, BaseRecoveryStrategy] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(ReobserveRecoveryStrategy())
        self.register(RefreshStateRecoveryStrategy())
        self.register(ReResolveTargetRecoveryStrategy())
        self.register(BoundedRetryRecoveryStrategy())
        self.register(FileInspectionRecoveryStrategy())
        self.register(AlternativeToolRecoveryStrategy())
        self.register(AskUserRecoveryStrategy())
        self.register(AbortRecoveryStrategy())

    def register(self, strategy: BaseRecoveryStrategy) -> None:
        """Register a recovery strategy."""
        self._strategies[strategy.name] = strategy

    def get_strategy(self, name: RecoveryStrategy | str) -> BaseRecoveryStrategy | None:
        """Retrieve strategy by enum or string."""
        if isinstance(name, str):
            try:
                name = RecoveryStrategy(name)
            except ValueError:
                # Handle RETRY alias
                if name == "RETRY":
                    name = RecoveryStrategy.BOUNDED_RETRY
                else:
                    return None
        return self._strategies.get(name)

    def select_strategy(self, diagnosis: DiagnosisResult, context: RecoveryContext) -> BaseRecoveryStrategy:
        """Select highest-priority matching strategy for the diagnosis."""
        # 1. Try recommended strategy first
        rec = diagnosis.recommended_strategy
        if rec == RecoveryStrategy.RETRY:
            rec = RecoveryStrategy.BOUNDED_RETRY
        strat = self._strategies.get(rec)
        if strat:
            return strat

        # 2. Try candidate strategies
        for cand in diagnosis.candidate_strategies:
            if cand == RecoveryStrategy.RETRY:
                cand = RecoveryStrategy.BOUNDED_RETRY
            strat = self._strategies.get(cand)
            if strat:
                return strat

        # 3. Safe fallback
        return self._strategies[RecoveryStrategy.ABORT]

    def select_first_available(
        self, diagnosis: DiagnosisResult, exclude: set[RecoveryStrategy] | None = None
    ) -> BaseRecoveryStrategy:
        """First registered candidate strategy that is not excluded, falling back to ABORT.

        `select_strategy` returns the recommended strategy even when it cannot actually run - a
        NOT_FOUND diagnosis always recommends ALTERNATIVE, because the diagnosis has no way to
        know whether an alternative tool is registered. This is how a caller steps over that.
        """
        excluded = exclude or set()
        for cand in diagnosis.candidate_strategies:
            normalised = RecoveryStrategy.BOUNDED_RETRY if cand == RecoveryStrategy.RETRY else cand
            if normalised in excluded:
                continue
            strat = self._strategies.get(normalised)
            if strat:
                return strat
        return self._strategies[RecoveryStrategy.ABORT]


_default_recovery_strategy_registry: RecoveryStrategyRegistry | None = None


def get_default_recovery_strategy_registry() -> RecoveryStrategyRegistry:
    """Return singleton RecoveryStrategyRegistry instance."""
    global _default_recovery_strategy_registry
    if _default_recovery_strategy_registry is None:
        _default_recovery_strategy_registry = RecoveryStrategyRegistry()
    return _default_recovery_strategy_registry
