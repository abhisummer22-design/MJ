"""AgentLoop executing continuous multi-step task workflows with strict bounds and checkpoint guards."""

from mj.agent.events import emit_agent_event
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.policy import AgentPolicyConfig
from mj.domain.task import Task
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.recovery.engine import RecoveryEngine
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.verification.engine import VerificationEngine
from mj.verification.models import EvaluationOutcome


class AgentLoop:
    """Bounded, continuous task control loop coordinating execution, permission, verification, and recovery."""

    def __init__(
        self,
        orchestrator: ActionOrchestrator,
        permission_engine: PermissionEngine,
        verification_engine: VerificationEngine,
        recovery_engine: RecoveryEngine,
        policy_config: AgentPolicyConfig | None = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.permission_engine = permission_engine
        self.verification_engine = verification_engine
        self.recovery_engine = recovery_engine
        self.config = policy_config or AgentPolicyConfig()

    async def run_task(
        self,
        task: Task,
        state: AgentState,
        context: ExecutionContext,
    ) -> AgentResult:
        """Execute a multi-step task with bounded iterations and checkpoint safety."""
        completed_step_count = 0
        total_steps = len(task.steps)

        for step in task.steps:
            # Checkpoint 1: Cancellation check before step
            if state.cancellation_requested:
                state.status = AgentStatus.CANCELLED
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
                await self.orchestrator.execute_step(
                    step=step,
                    permission_decision=perm_decision,
                    context=context,
                )

            # Checkpoint 3: Cancellation check after execution
            if state.cancellation_requested:
                state.status = AgentStatus.CANCELLED
                return AgentResult(
                    status=AgentStatus.CANCELLED,
                    task_id=task.task_id,
                    summary="Task was cancelled by user.",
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
                    permission_engine=self.permission_engine,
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

            # Step succeeded & verified
            completed_step_count += 1
            state.last_result = step.tool_result.data if step.tool_result else None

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
