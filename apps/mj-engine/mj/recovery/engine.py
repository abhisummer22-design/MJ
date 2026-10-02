"""Core RecoveryEngine / SelfHealingEngine orchestrating failure diagnosis, bounded self-healing loops, and verified recovery (Phase 2.14)."""

import asyncio
import logging
import uuid
from typing import Any

from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery.classifier import FailureClassifier
from mj.recovery.diagnosis import DiagnosisEngine
from mj.recovery.events import emit_recovery_event
from mj.recovery.guards import CircuitBreaker, LoopDetector, RecoveryGuard
from mj.recovery.history import RecoveryHistory
from mj.recovery.models import (
    DiagnosisResult,
    FailureClass,
    RecoveryAttempt,
    RecoveryDecision,
    RecoveryPlan,
    RecoveryResult,
    RecoveryStatus,
    RecoveryStrategy,
)
from mj.recovery.policies import RecoveryPolicyTable
from mj.recovery.strategies import (
    RecoveryContext,
    RecoveryStrategyRegistry,
    get_default_recovery_strategy_registry,
)
from mj.security.evaluator import PermissionEngine
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.verification.engine import VerificationEngine
from mj.verification.models import EvaluatedResult, EvaluationOutcome, VerificationResult
from mj.verification.observer import SystemObserver

logger = logging.getLogger("mj.recovery.engine")


class RecoveryEngine:
    """Coordinates failure recovery without bypassing security, permission, or verification layers."""

    def __init__(
        self,
        classifier: FailureClassifier | None = None,
        diagnosis_engine: DiagnosisEngine | None = None,
        strategy_registry: RecoveryStrategyRegistry | None = None,
        policy_table: RecoveryPolicyTable | None = None,
        guard: RecoveryGuard | None = None,
        history: RecoveryHistory | None = None,
        registry: ToolRegistry | None = None,
        observer: SystemObserver | None = None,
    ) -> None:
        self.classifier = classifier or FailureClassifier()
        self.registry = registry or get_default_tool_registry()
        self.diagnosis_engine = diagnosis_engine or DiagnosisEngine(classifier=self.classifier, registry=self.registry)
        self.strategy_registry = strategy_registry or get_default_recovery_strategy_registry()
        self.policy_table = policy_table or RecoveryPolicyTable()
        self.guard = guard or RecoveryGuard(registry=self.registry)
        self.history = history or RecoveryHistory()
        self.observer = observer or SystemObserver()

    def plan_recovery(
        self,
        step: TaskStep,
        tool_result: ToolResult | None = None,
        verification: VerificationResult | None = None,
        attempt_number: int = 1,
        recovery_id: str | None = None,
    ) -> RecoveryPlan:
        """Analyze failure and construct a guarded RecoveryPlan (Backwards-compatible API)."""
        rec_id = recovery_id or f"rec_{uuid.uuid4().hex[:12]}"
        tool_name = step.tool_call.tool_name if step.tool_call else "unknown_tool"

        # 1. Diagnose Failure
        diagnosis = self.diagnosis_engine.diagnose(
            tool_call=step.tool_call,
            tool_result=tool_result or step.tool_result,
            verification=verification,
        )

        # 2. Compute Failure Fingerprint
        err_code = (
            tool_result.error.code
            if tool_result and tool_result.error
            else (verification.error if verification else None)
        )
        fingerprint = self.classifier.compute_failure_fingerprint(
            tool_name=tool_name,
            failure_class=diagnosis.failure_class,
            error_code=err_code,
        )

        # 3. Evaluate Policy Decision
        decision = self.policy_table.evaluate(
            failure_class=diagnosis.failure_class,
            attempt_number=attempt_number,
            tool_name=tool_name,
        )

        # 4. Guard Validation
        recent_fps = self.history.get_fingerprints(rec_id)
        recent_strats = self.history.get_strategy_history(rec_id)
        is_safe, guard_reason = self.guard.validate_plan(
            decision=decision,
            attempt_number=attempt_number,
            max_attempts=self.policy_table.max_attempts,
            recent_fingerprints=recent_fps,
            current_fingerprint=fingerprint,
            strategy_history=recent_strats,
            tool_name=tool_name,
            arguments=step.tool_call.arguments if step.tool_call else {},
        )

        final_strategy = decision.strategy if is_safe else RecoveryStrategy.ABORT
        final_reason = decision.reason if is_safe else f"Guard rejection: {guard_reason}"

        return RecoveryPlan(
            recovery_id=rec_id,
            task_id=step.task_id,
            step_id=step.step_id,
            failure_type=diagnosis.failure_class,
            strategy=final_strategy,
            reason=final_reason,
            attempt_number=attempt_number,
            max_attempts=self.policy_table.max_attempts,
            alternative_tool=decision.alternative_tool,
            alternative_arguments=decision.alternative_arguments,
            backoff_seconds=decision.backoff_seconds if is_safe else 0.0,
        )

    async def recover_step(
        self,
        step: TaskStep,
        orchestrator: ActionOrchestrator,
        permission_engine: PermissionEngine,
        verification_engine: VerificationEngine,
        context: ExecutionContext | None = None,
        max_attempts: int = 3,
        cancellation_event: asyncio.Event | None = None,
    ) -> EvaluatedResult:
        """Execute a bounded, verified self-healing recovery pipeline for a failed TaskStep."""
        recovery_id = f"rec_{uuid.uuid4().hex[:12]}"
        exec_ctx = context or ExecutionContext(task_id=step.task_id, step_id=step.step_id)
        tool_name = step.tool_call.tool_name if step.tool_call else "unknown"

        await emit_recovery_event(
            "RECOVERY_STARTED",
            {
                "recovery_id": recovery_id,
                "task_id": step.task_id,
                "step_id": step.step_id,
                "tool_name": tool_name,
            },
        )

        for attempt in range(1, max_attempts + 1):
            # Check Cancellation before attempt
            if cancellation_event and cancellation_event.is_set():
                await emit_recovery_event(
                    "RECOVERY_ABORTED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": "Recovery cancelled by user.",
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.FAILED,
                    verified=False,
                    summary="Recovery was cancelled by user.",
                    user_action_required=False,
                )

            # 1. Deterministic Root-Cause Diagnosis
            diagnosis = self.diagnosis_engine.diagnose(
                tool_call=step.tool_call,
                tool_result=step.tool_result,
                verification=None,
            )

            # Compute fingerprint
            err_code = step.tool_result.error.code if step.tool_result and step.tool_result.error else None
            fingerprint = self.classifier.compute_failure_fingerprint(
                tool_name=tool_name,
                failure_class=diagnosis.failure_class,
                error_code=err_code,
            )

            # 2. Check Strict Non-Recoverable Cases
            if not diagnosis.is_recoverable:
                if diagnosis.requires_user:
                    await emit_recovery_event(
                        "RECOVERY_WAITING_USER",
                        {
                            "recovery_id": recovery_id,
                            "attempt": attempt,
                            "reason": diagnosis.reason,
                        },
                    )
                    return EvaluatedResult(
                        outcome=EvaluationOutcome.UNKNOWN,
                        verified=False,
                        summary=diagnosis.reason,
                        user_action_required=True,
                    )

                await emit_recovery_event(
                    "RECOVERY_ABORTED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": diagnosis.reason,
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.FAILED,
                    verified=False,
                    summary=f"Recovery aborted: {diagnosis.reason}",
                    user_action_required=False,
                )

            # 3. Create Recovery Context
            rec_context = RecoveryContext(
                recovery_id=recovery_id,
                step=step,
                diagnosis=diagnosis,
                attempt=attempt,
                max_attempts=max_attempts,
                orchestrator=orchestrator,
                permission_engine=permission_engine,
                verification_engine=verification_engine,
                observer=self.observer,
                tool_registry=self.registry,
                exec_context=exec_ctx,
                cancellation_event=cancellation_event,
                alternative_tool=self.policy_table.known_alternatives.get(tool_name),
            )

            # 4. Strategy Selection from Registry
            strategy = self.strategy_registry.select_strategy(diagnosis, rec_context)

            # A NOT_FOUND diagnosis always recommends the alternative-tool strategy, but the
            # diagnosis has no way to know whether an alternative is registered. When none is,
            # that strategy has nothing to switch to, and running it would abort with a complaint
            # about a tool that was never named - burying the actual failure. The diagnosis lists
            # ABORT as a candidate for exactly this case, so step over to it.
            if strategy.name == RecoveryStrategy.ALTERNATIVE and not rec_context.alternative_tool:
                strategy = self.strategy_registry.select_first_available(
                    diagnosis, exclude={RecoveryStrategy.ALTERNATIVE}
                )

            # The concrete decision that is about to run, so the guard inspects what actually
            # executes rather than the recommendation it was derived from.
            #
            # The guard used to be handed `diagnosis` here. It read `recommended_strategy` off
            # that, then asked the same object for `alternative_tool` - a field a DiagnosisResult
            # never has. So every NOT_FOUND recovery was rejected with "Alternative tool 'None'
            # is not registered in ToolRegistry", which hid the real failure behind a nonsense
            # one: ordinary commands like "open calculator" died with that as the only reason.
            # The alternative is on the context, which is where the strategy reads it from too.
            plan_decision = RecoveryDecision(
                strategy=strategy.name,
                reason=diagnosis.reason,
                alternative_tool=rec_context.alternative_tool,
                retry_allowed=strategy.name
                in {RecoveryStrategy.RETRY, RecoveryStrategy.BOUNDED_RETRY},
            )

            # 5. Guard & Safety Validation
            recent_fps = self.history.get_fingerprints(recovery_id)
            recent_strats = self.history.get_strategy_history(recovery_id)
            is_safe, guard_reason = self.guard.validate_plan(
                decision=plan_decision,
                attempt_number=attempt,
                max_attempts=max_attempts,
                recent_fingerprints=recent_fps,
                current_fingerprint=fingerprint,
                strategy_history=recent_strats,
                tool_name=tool_name,
                arguments=step.tool_call.arguments if step.tool_call else {},
            )

            # Record Fingerprint for current attempt
            self.history.record_fingerprint(recovery_id, fingerprint)

            if not is_safe:
                # Record Guard Failure in Circuit Breaker
                self.guard.circuit_breaker.record_failure(fingerprint)
                await emit_recovery_event(
                    "RECOVERY_ABORTED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": f"Guard rejection: {guard_reason}",
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.FAILED,
                    verified=False,
                    summary=f"Recovery aborted: Guard rejection: {guard_reason}",
                    user_action_required=False,
                )

            # 6. Bounded Exponential Backoff Delay
            backoff_delay = self.policy_table.compute_backoff(attempt) if attempt > 1 else 0.0
            if backoff_delay > 0:
                await asyncio.sleep(backoff_delay)

            # Emit Progress Event: Recovery Attempt Started
            await emit_recovery_event(
                "RECOVERY_ATTEMPT",
                {
                    "recovery_id": recovery_id,
                    "attempt": attempt,
                    "strategy": strategy.name.value,
                    "tool_name": tool_name,
                },
            )

            # 7. Execute Strategy
            # Self-healing runs a tool again, and that execution belongs to the same user request, so
            # it draws from the same budget the agent loop draws from. Without this, a request could
            # run AGENT_MAX_ITERATIONS steps and each of them several times over, which is what made a
            # stuck turn feel unstoppable.
            exec_context = rec_context.exec_context
            if exec_context is not None and not exec_context.claim_tool_execution():
                await emit_recovery_event(
                    "RECOVERY_ABORTED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": f"Tool execution budget of {exec_context.max_tool_executions} exhausted.",
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.FAILED,
                    verified=False,
                    summary=(
                        f"Stopped after {exec_context.max_tool_executions} tool actions. "
                        "This request was going in circles."
                    ),
                    user_action_required=False,
                )

            recovery_result = await strategy.recover(rec_context)

            # Record Attempt Record in History
            self.history.record_attempt(
                RecoveryAttempt(
                    attempt_id=f"att_{uuid.uuid4().hex[:8]}",
                    recovery_id=recovery_id,
                    attempt_number=attempt,
                    strategy=strategy.name,
                    tool_name=tool_name,
                    failure_before=diagnosis.failure_class.value,
                    result_status=recovery_result.status.value,
                    verification_status=recovery_result.verification_status.value,
                    duration_ms=recovery_result.duration_ms,
                )
            )

            # 8. Handle Strategy Outcomes
            if recovery_result.recovered and recovery_result.success:
                # Successful Recovery & Verified
                self.guard.circuit_breaker.reset(fingerprint)
                await emit_recovery_event(
                    "RECOVERY_SUCCEEDED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "strategy": strategy.name.value,
                        "summary": recovery_result.reason,
                    },
                )
                return recovery_result.evaluated_result or EvaluatedResult(
                    outcome=EvaluationOutcome.SUCCESS,
                    verified=True,
                    summary=recovery_result.reason,
                    verification=VerificationResult(
                        status=VerificationStatus.VERIFIED,
                        verified=True,
                        evidence=recovery_result.reason,
                        expected="Recovered execution",
                        actual="Verified successfully",
                    ),
                )

            if recovery_result.requires_user:
                # Escalation required
                await emit_recovery_event(
                    "RECOVERY_WAITING_USER",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": recovery_result.reason,
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.UNKNOWN,
                    verified=False,
                    summary=recovery_result.reason,
                    user_action_required=True,
                )

            if recovery_result.status in {RecoveryStatus.CANCELLED, RecoveryStatus.RECOVERY_ABORTED}:
                await emit_recovery_event(
                    "RECOVERY_ABORTED",
                    {
                        "recovery_id": recovery_id,
                        "attempt": attempt,
                        "reason": recovery_result.reason,
                    },
                )
                return EvaluatedResult(
                    outcome=EvaluationOutcome.FAILED,
                    verified=False,
                    summary=f"Recovery aborted: {recovery_result.reason}",
                    user_action_required=False,
                )

        # Exhausted all recovery attempts
        await emit_recovery_event(
            "RECOVERY_FAILED",
            {
                "recovery_id": recovery_id,
                "attempts": max_attempts,
                "reason": "Max recovery attempts exhausted without verified success.",
            },
        )

        return EvaluatedResult(
            outcome=EvaluationOutcome.FAILED,
            verified=False,
            summary="Self-healing recovery exhausted maximum permitted attempts.",
            user_action_required=False,
        )


# Alias for explicit SelfHealing naming
SelfHealingEngine = RecoveryEngine
