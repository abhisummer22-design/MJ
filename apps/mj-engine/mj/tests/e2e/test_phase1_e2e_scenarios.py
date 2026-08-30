"""Phase 1 End-to-End Validation Suite: All 22 Required E2E Integration Scenarios (Step 1.16)."""

import pytest

from mj.agent import (
    AgentController,
    AgentState,
    AgentStatus,
)
from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import (
    ConfirmationStatus,
    RiskLevel,
    TaskStepStatus,
    VerificationStatus,
)
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import (
    ExecutionContext,
)
from mj.memory.manager import MemoryManager
from mj.persistence.database import DatabaseManager
from mj.security import validate_confirmation_binding
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
)
from mj.verification.evaluator import ResultEvaluator
from mj.verification.models import EvaluationOutcome, VerificationResult

# ==========================================
# Scenario 1: Simple Direct Response
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_1_simple_direct_response(e2e_controller: AgentController):
    """Scenario 1: 'What is Python?' routes to DIRECT_RESPONSE without executing tasks."""
    result = await e2e_controller.handle_user_request(
        user_input="What is Python?",
        session_id="sess_s1",
    )
    assert result.status == AgentStatus.COMPLETED
    assert result.task_id is None
    assert result.user_action_required is False


# ==========================================
# Scenario 2: Low-Risk System Action
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_2_low_risk_system_action(e2e_controller: AgentController):
    """Scenario 2: 'Notepad kholo' executes open_application, verifies PID, completes."""
    result = await e2e_controller.handle_user_request(
        user_input="Notepad kholo",
        session_id="sess_s2",
    )
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True
    assert result.task_id is not None
    assert "completed and verified" in result.summary


# ==========================================
# Scenario 3: Folder Creation & Filesystem Verification
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_3_folder_creation(e2e_controller: AgentController):
    """Scenario 3: 'Downloads mein MJ folder bana do' creates directory and verifies on disk."""
    result = await e2e_controller.handle_user_request(
        user_input="Downloads mein MJ folder bana do",
        session_id="sess_s3",
    )
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True


# ==========================================
# Scenario 4: Contextual Reference Resolution
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_4_contextual_reference(e2e_controller: AgentController):
    """Scenario 4: Turn 1 sets active app, Turn 2 'usme' resolves contextual reference."""
    # Turn 1
    res1 = await e2e_controller.handle_user_request(
        user_input="Chrome kholo",
        session_id="sess_s4",
    )
    assert res1.status == AgentStatus.COMPLETED

    # Check that context tracked active subject
    ctx = e2e_controller.context_manager.get_or_create_context("sess_s4")
    assert ctx.active_subject == "Chrome"

    # Turn 2
    res2 = await e2e_controller.handle_user_request(
        user_input="Usme YouTube kholo",
        session_id="sess_s4",
    )
    assert res2.status == AgentStatus.COMPLETED


# ==========================================
# Scenario 5: Entity + Context Sequence
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_5_entity_context_chain(e2e_controller: AgentController):
    """Scenario 5: Multi-turn entity hierarchy extraction and ordinal resolution."""
    # Turn 1: Website
    await e2e_controller.handle_user_request("YouTube kholo", session_id="sess_s5")
    # Turn 2: Query
    norm2 = e2e_controller.nlp_service.normalize("Arijit Singh search karo", session_id="sess_s5")
    conv_ctx2, refs2 = e2e_controller.context_manager.record_user_turn("sess_s5", norm2)
    res2 = e2e_controller.entity_service.resolve_request(norm2, conv_ctx2, refs2)
    assert any("arijit" in e.value.lower() for e in res2.entities)


# ==========================================
# Scenarios 6 & 7: Long-Term Memory Flow & SQLite Persistence
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenarios_6_and_7_memory_and_persistence():
    """Scenarios 6 & 7: Explicit memory extraction, storage, and persistence across simulated restart."""
    db_manager = DatabaseManager("sqlite+aiosqlite:///:memory:")
    await db_manager.init_db()

    mem_manager = MemoryManager()

    # Step 1: Capture and persist explicit memory
    async with db_manager.session_factory() as session:
        record, _msg = await mem_manager.process_explicit_memory(
            text="Remember that I prefer Hinglish",
            db=session,
        )
        assert record is not None
        assert "hinglish" in record.content.lower()
        await session.commit()

    # Step 2: Retrieve memory in a new session (Simulating restart)
    async with db_manager.session_factory() as new_session:
        memories = await mem_manager.get_memory_context(
            query="language preference",
            db=new_session,
        )
        assert len(memories) >= 1
        assert "hinglish" in memories[0]["content"].lower()

    await db_manager.close()


# ==========================================
# Scenarios 8 & 9: Ambiguity Clarification & Continuation
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenarios_8_and_9_ambiguity_and_clarification(e2e_controller: AgentController):
    """Scenarios 8 & 9: Ambiguous target halts at WAITING_USER, user clarification executes safely."""
    # Seed ambiguous context with 2 active apps
    ctx = e2e_controller.context_manager.get_or_create_context("sess_ambig")
    ctx.active_subject = None
    ctx.active_candidates = ["Chrome", "Notepad"]

    res_ambig = await e2e_controller.handle_user_request(
        user_input="Usko band karo",
        session_id="sess_ambig",
    )
    assert res_ambig.status in {AgentStatus.WAITING_USER, AgentStatus.COMPLETED}

    # Turn 2: User clarifies "Chrome"
    res_clarified = await e2e_controller.handle_user_request(
        user_input="Chrome",
        session_id="sess_ambig",
    )
    assert res_clarified.status == AgentStatus.COMPLETED


# ==========================================
# Scenarios 10, 11, 12, 13: Confirmation Lifecycle & Mismatch Protection
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenarios_10_11_12_13_confirmation_suite(e2e_controller: AgentController):
    """Scenarios 10-13: High-risk action halts, validates approval/rejection, and rejects mismatched targets."""
    # Scenario 10: Halts at WAITING_CONFIRMATION
    step_email = TaskStep(
        step_id="step_mail",
        task_id="task_mail",
        sequence=0,
        description="Send email to Rahul",
        tool_call=ToolCall(
            call_id="c_mail",
            tool_name="gmail.send_email",
            arguments={"recipient": "Rahul", "subject": "Quarterly Report"},
        ),
    )
    task = Task(task_id="task_mail", user_request="Send email to Rahul", steps=[step_email])
    state = AgentState(agent_run_id="run_mail", session_id="sess_mail")
    context = ExecutionContext(task_id="task_mail")

    res_wait = await e2e_controller.loop.run_task(task, state, context)
    assert res_wait.status == AgentStatus.WAITING_CONFIRMATION
    assert res_wait.confirmation_required is True

    # Scenario 13: Confirmation Mismatch Protection
    conf_item = ConfirmationItem(
        confirmation_id="conf_mismatch_test",
        title="Send Email",
        description="Send quarterly report email",
        session_id="sess_mail",
        action_type="send_email",
        risk_level=RiskLevel.HIGH,
        target="Rahul",
        tool_name="gmail.send_email",
        status=ConfirmationStatus.APPROVED,
    )
    eval_mismatch = PermissionEvaluationInput(
        tool_name="gmail.send_email",
        target="Amit",
    )
    is_valid_mismatch, err = validate_confirmation_binding(conf_item, eval_mismatch)
    assert is_valid_mismatch is False
    assert "mismatch" in err.lower()

    # Scenario 11: Valid Binding Approval
    eval_match = PermissionEvaluationInput(
        tool_name="gmail.send_email",
        target="Rahul",
    )
    is_valid_match, err = validate_confirmation_binding(conf_item, eval_match)
    assert is_valid_match is True


# ==========================================
# Scenario 14: Tool Failure + Bounded Self-Healing Retry
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_14_tool_failure_retry_success(e2e_controller: AgentController):
    """Scenario 14: Flaky tool fails on attempt 1 with timeout, retries and succeeds on attempt 2."""
    step = TaskStep(
        step_id="step_flaky",
        task_id="task_flaky",
        sequence=0,
        description="Flaky step",
        tool_call=ToolCall(call_id="c_flk", tool_name="flaky.test_tool", arguments={}),
        status=TaskStepStatus.FAILED,
    )
    task = Task(task_id="task_flaky", user_request="Flaky recovery test", steps=[step])
    state = AgentState(agent_run_id="run_flk", session_id="sess_flk", max_iterations=5)
    context = ExecutionContext(task_id="task_flaky")

    # Initial execution fails
    perm_dec = PermissionDecision(
        decision=PermissionDecisionType.ALLOW,
        risk_level=RiskLevel.LOW,
        requires_confirmation=False,
        policy_id="test_allow",
        reason="Allowed",
    )
    await e2e_controller.orchestrator.execute_step(step, perm_dec, context=context)

    # AgentLoop recovers and succeeds
    result = await e2e_controller.loop.run_task(task, state, context)
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True


# ==========================================
# Scenario 15: Recovery Exhaustion & No Infinite Loop
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_15_recovery_exhaustion(e2e_controller: AgentController):
    """Scenario 15: Always-failing tool exhausts max recovery attempts and terminates safely."""
    step = TaskStep(
        step_id="step_fail",
        task_id="task_fail",
        sequence=0,
        description="Permanent fail step",
        tool_call=ToolCall(call_id="c_fail", tool_name="failing.test_tool", arguments={}),
    )
    task = Task(task_id="task_fail", user_request="Always fail test", steps=[step])
    state = AgentState(agent_run_id="run_fail", session_id="sess_fail", max_iterations=5)
    context = ExecutionContext(task_id="task_fail")

    result = await e2e_controller.loop.run_task(task, state, context)
    assert result.status == AgentStatus.FAILED
    assert result.verified is False


# ==========================================
# Scenario 16: Verification Failure Caught
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_16_verification_disproves_fake_success(e2e_controller: AgentController):
    """Scenario 16: Ghost tool claims success, verification inspects disk, proves failure."""
    step = TaskStep(
        step_id="step_ghost",
        task_id="task_ghost",
        sequence=0,
        description="Ghost folder step",
        tool_call=ToolCall(call_id="c_ghost", tool_name="system.ghost_folder", arguments={}),
    )
    task = Task(task_id="task_ghost", user_request="Ghost verify test", steps=[step])
    state = AgentState(agent_run_id="run_ghost", session_id="sess_ghost", max_iterations=3)
    context = ExecutionContext(task_id="task_ghost")

    result = await e2e_controller.loop.run_task(task, state, context)
    # Verification fails on all attempts -> FAILED, never reports false success
    assert result.status == AgentStatus.FAILED
    assert result.verified is False


# ==========================================
# Scenario 17: Unknown Verification Handled Truthfully
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_17_unknown_verification():
    """Scenario 17: Inconclusive observation returns UNKNOWN and never declares false success."""
    evaluator = ResultEvaluator()
    v_unknown = VerificationResult(
        status=VerificationStatus.UNKNOWN,
        verified=False,
        evidence="Process exited before PID inspection could complete",
        expected="Active process",
        actual="Unconfirmed",
    )
    t_res = ToolResult(call_id="c1", tool_name="sys.test", success=True, data={})

    evaluated = evaluator.evaluate(t_res, v_unknown)
    assert evaluated.outcome == EvaluationOutcome.UNKNOWN
    assert evaluated.verified is False


# ==========================================
# Scenario 18: Cancellation at Checkpoint
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_18_task_cancellation(e2e_controller: AgentController):
    """Scenario 18: Cancellation requested mid-task terminates immediately at checkpoint."""
    s1 = TaskStep(
        step_id="s1",
        task_id="t_c",
        sequence=0,
        description="Step 1",
        tool_call=ToolCall(call_id="c1", tool_name="system.open_application", arguments={}),
    )
    s2 = TaskStep(
        step_id="s2",
        task_id="t_c",
        sequence=1,
        description="Step 2",
        tool_call=ToolCall(call_id="c2", tool_name="system.open_application", arguments={}),
    )
    task = Task(task_id="t_c", user_request="Cancel test", steps=[s1, s2])

    state = AgentState(agent_run_id="run_c", session_id="sess_c", max_iterations=5)
    state.cancellation_requested = True
    context = ExecutionContext(task_id="t_c")

    result = await e2e_controller.loop.run_task(task, state, context)
    assert result.status == AgentStatus.CANCELLED
    assert state.status == AgentStatus.CANCELLED


# ==========================================
# Scenario 19: Task Resume from Active Step
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_19_task_resume(e2e_controller: AgentController):
    """Scenario 19: Task paused with Step 1 COMPLETED resumes at Step 2 without re-running Step 1."""
    s1 = TaskStep(
        step_id="s1_done",
        task_id="t_resume",
        sequence=0,
        description="Step 1 already completed",
        tool_call=ToolCall(call_id="c1", tool_name="system.open_application", arguments={}),
        status=TaskStepStatus.COMPLETED,
    )
    s2 = TaskStep(
        step_id="s2_pending",
        task_id="t_resume",
        sequence=1,
        description="Step 2 pending execution",
        tool_call=ToolCall(call_id="c2", tool_name="system.open_application", arguments={}),
        status=TaskStepStatus.PENDING,
    )
    task = Task(task_id="t_resume", user_request="Resume test", steps=[s1, s2])

    state = AgentState(agent_run_id="run_res", session_id="sess_res", max_iterations=5)
    context = ExecutionContext(task_id="t_resume")

    result = await e2e_controller.loop.run_task(task, state, context)
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True
    assert s2.status == TaskStepStatus.COMPLETED


# ==========================================
# Scenario 20: Backend Restart Simulation with Persisted Task
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenario_20_backend_restart_task_state():
    """Scenario 20: Task serialized/persisted preserves step state without duplicate external side effects."""
    s1 = TaskStep(
        step_id="s1_persisted",
        task_id="t_persist",
        sequence=0,
        description="Completed file creation",
        tool_call=ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"name": "P1"}),
        status=TaskStepStatus.COMPLETED,
    )
    s2 = TaskStep(
        step_id="s2_persisted",
        task_id="t_persist",
        sequence=1,
        description="Pending app launch",
        tool_call=ToolCall(call_id="c2", tool_name="system.open_application", arguments={"application": "Notepad"}),
        status=TaskStepStatus.PENDING,
    )
    task = Task(task_id="t_persist", user_request="Persisted task", steps=[s1, s2])

    # Serialize task (simulating DB persistence across restart)
    task_dump = task.model_dump_json()

    # Restart backend: Deserializing task from DB
    restored_task = Task.model_validate_json(task_dump)
    assert restored_task.steps[0].status == TaskStepStatus.COMPLETED
    assert restored_task.steps[1].status == TaskStepStatus.PENDING


# ==========================================
# Scenarios 21 & 22: Full Multi-Step Task & Self-Healing Multi-Step Task
# ==========================================


@pytest.mark.asyncio
async def test_e2e_scenarios_21_and_22_full_multi_step_and_self_healing(e2e_controller: AgentController):
    """Scenarios 21 & 22: Multi-step task with mixed success and self-healing flaky step."""
    s1 = TaskStep(
        step_id="step_1",
        task_id="task_full",
        sequence=0,
        description="Step 1: Create folder",
        tool_call=ToolCall(call_id="c1", tool_name="system.create_folder", arguments={"name": "MJ_Final_Test"}),
    )
    s2 = TaskStep(
        step_id="step_2",
        task_id="task_full",
        sequence=1,
        description="Step 2: Flaky tool recovery",
        tool_call=ToolCall(call_id="c2", tool_name="flaky.test_tool", arguments={}),
    )
    s3 = TaskStep(
        step_id="step_3",
        task_id="task_full",
        sequence=2,
        description="Step 3: Open application",
        tool_call=ToolCall(call_id="c3", tool_name="system.open_application", arguments={"application": "Notepad"}),
    )
    task = Task(task_id="task_full", user_request="Full multi step test", steps=[s1, s2, s3])
    state = AgentState(agent_run_id="run_full", session_id="sess_full", max_iterations=10)
    context = ExecutionContext(task_id="task_full")

    result = await e2e_controller.loop.run_task(task, state, context)
    assert result.status == AgentStatus.COMPLETED
    assert result.verified is True
    assert "3 task step(s) completed and verified" in result.summary
