"""AgentLoop executing continuous multi-step task workflows with strict bounds and checkpoint guards."""

from collections.abc import Awaitable, Callable
from typing import Any

from mj.agent.events import emit_agent_event
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.policy import AgentPolicyConfig
from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import TaskStatus, TaskStepStatus
from mj.domain.task import Task
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery.engine import RecoveryEngine
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.verification.engine import VerificationEngine
from mj.verification.models import EvaluationOutcome


class _ApprovedPermissions:
    """The permission engine, with the user's approvals attached to the steps they were given for.

    Recovery re-checks permission before it retries a step. Without this a step the user approved, that ran
    and then failed verification, could not be retried: the retry was judged as a fresh request for a
    confirmation-gated action and refused, and the task ended as failed for something that had been allowed.
    The approval still has to match the retried call (same tool, target and arguments) to count, so a
    recovery that swaps in a different tool is still stopped.
    """

    def __init__(self, engine: PermissionEngine, approvals: dict[str, ConfirmationItem]) -> None:
        self._engine = engine
        self._approvals = approvals

    def evaluate(self, input_data: PermissionEvaluationInput) -> Any:
        approval = self._approvals.get(input_data.step_id or "")
        if approval is not None and input_data.existing_confirmation is None:
            input_data = input_data.model_copy(update={"existing_confirmation": approval})
        return self._engine.evaluate(input_data)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._engine, name)


class AgentLoop:
    """Bounded, continuous task control loop coordinating execution, permission, verification, and recovery."""

    def __init__(
        self,
        orchestrator: ActionOrchestrator,
        permission_engine: PermissionEngine,
        verification_engine: VerificationEngine,
        recovery_engine: RecoveryEngine,
        policy_config: AgentPolicyConfig | None = None,
        task_saver: Callable[..., Awaitable[Any]] | None = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.permission_engine = permission_engine
        self.verification_engine = verification_engine
        self.recovery_engine = recovery_engine
        self.config = policy_config or AgentPolicyConfig()
        # Optional so the loop can be exercised without a database; the controller
        # supplies mj.agent.task_store.save_task in the running engine.
        self.task_saver = task_saver

    async def _save(
        self,
        task: Task,
        status: TaskStatus,
        summary: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Record task progress, never letting a persistence problem stop execution."""
        if self.task_saver is None:
            return
        try:
            await self.task_saver(task, status, summary=summary, error_message=error_message)
        except Exception:
            import logging

            logging.getLogger("mj.agent.loop").warning("Failed to persist task state", exc_info=True)

    async def run_task(
        self,
        task: Task,
        state: AgentState,
        context: ExecutionContext,
        approvals: dict[str, ConfirmationItem] | None = None,
    ) -> AgentResult:
        """Execute a multi-step task with bounded iterations and checkpoint safety.

        Steps already marked COMPLETED are skipped, so calling this again on a task
        loaded from the database resumes it instead of redoing finished work.

        `approvals` maps a step id to the confirmation the user approved for it. That is how a task that
        stopped at WAITING_CONFIRMATION continues: the permission engine then checks that the approval is
        for exactly this tool, target and arguments, unexpired, and lets the step run. Without an approval a
        step that needs one stops again, as it always did.
        """
        permissions: Any = _ApprovedPermissions(self.permission_engine, approvals) if approvals else self.permission_engine
        completed_step_count = sum(1 for s in task.steps if s.status == TaskStepStatus.COMPLETED)
        total_steps = len(task.steps)
        await self._save(task, TaskStatus.RUNNING)

        for step in task.steps:
            # Already done on an earlier run of this task - resuming must not repeat it.
            if step.status == TaskStepStatus.COMPLETED:
                continue

            # Checkpoint 1: Cancellation check before step
            if state.cancellation_requested:
                state.status = AgentStatus.CANCELLED
                task.current_step_id = step.step_id
                # Saved as PAUSED, not cancelled: the finished steps are real work and
                # the rest can still be picked up later.
                await self._save(task, TaskStatus.PAUSED, summary="Paused by user interrupt.")
                await emit_agent_event(
                    "AGENT_CANCELLED",
                    {
                        "agent_run_id": state.agent_run_id,
                        "task_id": task.task_id,
                        "step_id": step.step_id,
                    },
                )
                return AgentResult(
                    status=AgentStatus.CANCELLED,
                    task_id=task.task_id,
                    summary="Task was cancelled by user.",
                    metadata={"resumable": True, "completed_steps": completed_step_count},
                )

            # Checkpoint 2: Iteration bound check
            state.iteration += 1
            if state.iteration > state.max_iterations:
                state.status = AgentStatus.ABORTED
                await emit_agent_event(
                    "AGENT_ABORTED",
                    {
                        "agent_run_id": state.agent_run_id,
                        "task_id": task.task_id,
                        "reason": f"Maximum iteration limit ({state.max_iterations}) exceeded.",
                    },
                )
                return AgentResult(
                    status=AgentStatus.ABORTED,
                    task_id=task.task_id,
                    summary=f"Agent loop exceeded maximum iterations limit ({state.max_iterations}).",
                    error="MAX_ITERATIONS_EXCEEDED",
                )

            state.current_step_id = step.step_id
            state.status = AgentStatus.EXECUTING

            await emit_agent_event(
                "AGENT_STEP_STARTED",
                {
                    "agent_run_id": state.agent_run_id,
                    "task_id": task.task_id,
                    "step_id": step.step_id,
                    "sequence": step.sequence,
                    "iteration": state.iteration,
                    # Sent on start, not just on completion: the UI shows "step 2 of 3"
                    # while the step is running, which is when the user is watching.
                    "completed_steps": completed_step_count,
                    "total_steps": total_steps,
                    "description": step.description,
                    "tool_name": step.tool_call.tool_name if step.tool_call else None,
                },
            )

            # 1. Permission Evaluation
            target_str = str(
                step.tool_call.arguments.get("destination")
                or step.tool_call.arguments.get("target")
                or step.tool_call.arguments.get("source")
                or step.tool_call.arguments.get("path")
                or step.tool_call.arguments.get("application")
                or "system_target"
            ) if step.tool_call else ""

            if step.tool_call:
                perm_input = PermissionEvaluationInput(
                    tool_name=step.tool_call.tool_name,
                    target=target_str,
                    action_arguments=step.tool_call.arguments,
                    task_id=task.task_id,
                    step_id=step.step_id,
                    existing_confirmation=(approvals or {}).get(step.step_id),
                )
                perm_decision = self.permission_engine.evaluate(perm_input)
            else:
                perm_decision = None

            # Handle Confirmation Requirement
            if perm_decision and perm_decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION:
                state.status = AgentStatus.WAITING_CONFIRMATION
                import uuid
                conf_id = f"conf_{uuid.uuid4().hex[:8]}"
                try:
                    from mj.confirmation.models import ConfirmationCreateRequest
                    from mj.confirmation.service import ConfirmationService
                    from mj.domain.enums import RiskLevel
                    from mj.persistence.database import get_db_manager

                    db_manager = get_db_manager()
                    async with db_manager.session() as db:
                        conf_service = ConfirmationService(db)
                        await conf_service.request_confirmation(
                            ConfirmationCreateRequest(
                                tool_name=step.tool_call.tool_name,
                                risk_level=RiskLevel(perm_decision.risk_level.value) if getattr(perm_decision, "risk_level", None) else RiskLevel.HIGH,
                                title=f"Confirm action: {step.tool_call.tool_name}",
                                description=perm_decision.reason,
                                target=target_str,
                                arguments=step.tool_call.arguments,
                                task_id=task.task_id,
                                step_id=step.step_id,
                            ),
                            confirmation_id=conf_id,
                        )
                except Exception as err:  # noqa: BLE001
                    import logging
                    logging.getLogger("mj.agent.loop").warning(f"Failed to persist confirmation: {err}")


                await emit_agent_event(
                    "CONFIRMATION_REQUIRED",
                    {
                        "agent_run_id": state.agent_run_id,
                        "confirmation_id": conf_id,
                        "task_id": task.task_id,
                        "step_id": step.step_id,
                        "tool_name": step.tool_call.tool_name,
                        "risk_level": perm_decision.risk_level.value if getattr(perm_decision, "risk_level", None) else "HIGH",
                        "target": str(step.tool_call.arguments.get("path") or step.tool_call.arguments.get("application") or ""),
                        "reason": perm_decision.reason,
                        "arguments_summary": step.tool_call.arguments,
                    },
                )
                await emit_agent_event(
                    "AGENT_WAITING_CONFIRMATION",
                    {
                        "agent_run_id": state.agent_run_id,
                        "confirmation_id": conf_id,
                        "task_id": task.task_id,
                        "step_id": step.step_id,
                        "reason": perm_decision.reason,
                    },
                )
                # Recorded as waiting, not left as RUNNING: a RUNNING task belongs to a live process, so the
                # next startup would sweep it up as interrupted (and fail it if it had done nothing yet),
                # taking the action the user is about to approve with it.
                task.current_step_id = step.step_id
                await self._save(task, TaskStatus.AWAITING_CONFIRMATION, summary=perm_decision.reason)
                return AgentResult(
                    status=AgentStatus.WAITING_CONFIRMATION,
                    task_id=task.task_id,
                    confirmation_required=True,
                    summary=perm_decision.reason,
                    metadata={"confirmation_id": conf_id},
                )

            # Handle Permission Deny
            if perm_decision and perm_decision.decision == PermissionDecisionType.DENY:
                state.status = AgentStatus.ABORTED
                await emit_agent_event(
                    "AGENT_ABORTED",
                    {
                        "agent_run_id": state.agent_run_id,
                        "task_id": task.task_id,
                        "step_id": step.step_id,
                        "reason": perm_decision.reason,
                    },
                )
                return AgentResult(
                    status=AgentStatus.ABORTED,
                    task_id=task.task_id,
                    summary=f"Action blocked by permission policy: {perm_decision.reason}",
                    error="PERMISSION_DENIED",
                )

            # 2. Execute Step via ActionOrchestrator
            if perm_decision:
                # The iteration bound above counts planned steps, not tools run. Self-healing can
                # re-execute a failed step several times without incrementing it, so the real number
                # of tools a request can run is larger than `max_iterations` suggests. Counted here,
                # at the one place both paths pass through, so the budget covers all of them.
                if context is not None and not context.claim_tool_execution():
                    state.status = AgentStatus.ABORTED
                    await emit_agent_event(
                        "AGENT_ABORTED",
                        {
                            "agent_run_id": state.agent_run_id,
                            "task_id": task.task_id,
                            "step_id": step.step_id,
                            "reason": f"Tool execution budget of {context.max_tool_executions} exhausted.",
                        },
                    )
                    return AgentResult(
                        status=AgentStatus.ABORTED,
                        task_id=task.task_id,
                        summary=(
                            f"Stopped after {context.max_tool_executions} tool actions. "
                            "This request was going in circles."
                        ),
                        error="TOOL_EXECUTION_BUDGET_EXHAUSTED",
                    )
                await self.orchestrator.execute_step(
                    step=step,
                    permission_decision=perm_decision,
                    context=context,
                )

            # Checkpoint 3: Cancellation check after execution
            if state.cancellation_requested:
                state.status = AgentStatus.CANCELLED
                task.current_step_id = step.step_id
                await self._save(task, TaskStatus.PAUSED, summary="Paused by user interrupt.")
                return AgentResult(
                    status=AgentStatus.CANCELLED,
                    task_id=task.task_id,
                    summary="Task was cancelled by user.",
                    metadata={"resumable": True, "completed_steps": completed_step_count},
                )

            # 3. Post-Execution Verification
            state.status = AgentStatus.VERIFYING
            await emit_agent_event(
                "VERIFYING",
                {
                    "agent_run_id": state.agent_run_id,
                    "task_id": task.task_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_call.tool_name if step.tool_call else None,
                },
            )
            evaluated = await self.verification_engine.verify_step(step)

            # 4. Handle Failure / Trigger Self-Healing
            if evaluated.outcome != EvaluationOutcome.SUCCESS:
                state.status = AgentStatus.RECOVERING
                await emit_agent_event(
                    "AGENT_RECOVERY_STARTED",
                    {
                        "agent_run_id": state.agent_run_id,
                        "task_id": task.task_id,
                        "step_id": step.step_id,
                    },
                )

                recovered_eval = await self.recovery_engine.recover_step(
                    step=step,
                    orchestrator=self.orchestrator,
                    permission_engine=permissions,
                    verification_engine=self.verification_engine,
                    context=context,
                    max_attempts=self.config.AGENT_MAX_RECOVERY_LOOPS,
                )

                if recovered_eval.user_action_required:
                    state.status = AgentStatus.WAITING_USER
                    await emit_agent_event(
                        "AGENT_WAITING_USER",
                        {
                            "agent_run_id": state.agent_run_id,
                            "task_id": task.task_id,
                            "step_id": step.step_id,
                            "reason": recovered_eval.summary,
                        },
                    )
                    return AgentResult(
                        status=AgentStatus.WAITING_USER,
                        task_id=task.task_id,
                        user_action_required=True,
                        summary=recovered_eval.summary,
                    )

                if recovered_eval.outcome != EvaluationOutcome.SUCCESS:
                    state.status = AgentStatus.FAILED
                    is_partial = completed_step_count > 0
                    task.current_step_id = step.step_id
                    await self._save(
                        task,
                        TaskStatus.FAILED,
                        summary=f"Task stopped at step '{step.step_id}': {recovered_eval.summary}",
                        error_message="STEP_EXECUTION_FAILED",
                    )
                    await emit_agent_event(
                        "AGENT_FAILED",
                        {
                            "agent_run_id": state.agent_run_id,
                            "task_id": task.task_id,
                            "step_id": step.step_id,
                            "partial": is_partial,
                        },
                    )
                    return AgentResult(
                        status=AgentStatus.FAILED,
                        task_id=task.task_id,
                        partial=is_partial,
                        summary=f"Task stopped at step '{step.step_id}': {recovered_eval.summary}",
                        error="STEP_EXECUTION_FAILED",
                    )

            # Step succeeded & verified. Nothing marked a successful step COMPLETED
            # before - only the recovery strategies did - so a resumed task had no way
            # to tell finished steps from pending ones.
            step.status = TaskStepStatus.COMPLETED
            completed_step_count += 1
            state.last_result = step.tool_result.data if step.tool_result else None
            task.current_step_id = step.step_id
            await self._save(task, TaskStatus.RUNNING)

            await emit_agent_event(
                "AGENT_STEP_COMPLETED",
                {
                    "agent_run_id": state.agent_run_id,
                    "task_id": task.task_id,
                    "step_id": step.step_id,
                    "completed_steps": completed_step_count,
                    "total_steps": total_steps,
                },
            )

        # All Steps Completed and Verified
        state.status = AgentStatus.COMPLETED
        await self._save(
            task,
            TaskStatus.COMPLETED,
            summary=f"All {completed_step_count} task step(s) completed and verified successfully.",
        )
        await emit_agent_event(
            "AGENT_COMPLETED",
            {
                "agent_run_id": state.agent_run_id,
                "task_id": task.task_id,
                "completed_steps": completed_step_count,
            },
        )

        return AgentResult(
            status=AgentStatus.COMPLETED,
            task_id=task.task_id,
            verified=True,
            summary=f"All {completed_step_count} task step(s) completed and verified successfully.",
        )
