"""Integration Test Suite for Phase 2.12 Overwrite Safety Hardening.

Verifies the full production pipeline:
AgentController -> ToolRegistry -> PermissionEngine -> ConfirmationService ->
FileOperationsTool -> FileOperationService -> Disk -> Verification -> TaskManager.
"""

from pathlib import Path

import pytest

from mj.agent.controller import AgentController
from mj.agent.models import AgentResult, AgentStatus
from mj.confirmation.service import ConfirmationService
from mj.domain.enums import ConfirmationStatus
from mj.persistence.database import get_db_manager


@pytest.mark.asyncio
async def test_agent_controller_collision_requires_confirmation_and_blocks_unauthorized_overwrite(tmp_path: Path):
    """Real AgentController detects destination collision, requests confirmation, and prevents unauthorized overwrite."""
    src = tmp_path / "production_source.txt"
    dst = tmp_path / "production_target.txt"

    src.write_text("NEW_CONTENT_FROM_SOURCE", encoding="utf-8")
    dst.write_text("ORIGINAL_DESTINATION_CONTENT", encoding="utf-8")

    from mj.persistence.database import init_database
    await init_database()

    controller = AgentController()

    session_id = "test_sess_overwrite_1"

    # 1. User issues copy request where destination already exists
    prompt = f"copy file {src} to {dst}"
    result: AgentResult = await controller.handle_user_request(prompt, session_id=session_id)

    # 2. Must be intercepted at Permission/Confirmation gate
    assert result.status == AgentStatus.WAITING_CONFIRMATION
    assert result.confirmation_required is True
    assert "already exists" in result.summary.lower()

    conf_id = result.metadata.get("confirmation_id")
    assert conf_id is not None

    # 3. Disk Verification: Destination MUST NOT be mutated prior to approval
    assert dst.read_text(encoding="utf-8") == "ORIGINAL_DESTINATION_CONTENT"
    assert src.read_text(encoding="utf-8") == "NEW_CONTENT_FROM_SOURCE"

    # 4. User Approves Confirmation in Database
    db_manager = get_db_manager()
    async with db_manager.session() as db:
        conf_service = ConfirmationService(db)
        approved_item = await conf_service.approve_confirmation(conf_id, resolved_by="user")
        assert approved_item.status == ConfirmationStatus.APPROVED

    # 5. Direct Execution with Approved Confirmation
    from mj.domain.task import TaskStep
    from mj.domain.tool import ToolCall
    from mj.execution.models import ExecutionContext
    from mj.security.evaluator import PermissionEngine
    from mj.security.models import PermissionDecisionType, PermissionEvaluationInput

    perm_engine = PermissionEngine()
    eval_input = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(dst),
        action_arguments={"operation": "copy", "source": str(src), "destination": str(dst)},
        task_id=approved_item.task_id,
        existing_confirmation=approved_item,
    )
    decision = perm_engine.evaluate(eval_input)
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.confirmation_id == conf_id

    # Execute step through ActionOrchestrator
    step = TaskStep(
        step_id="step_1",
        task_id=approved_item.task_id or "task_1",
        sequence=0,
        description="Execute copy with overwrite",
        tool_call=ToolCall(
            call_id="call_1",
            tool_name="system.file_operations",
            arguments={"operation": "copy", "source": str(src), "destination": str(dst)},
            task_id=approved_item.task_id,
            step_id="step_1",
        ),
    )
    tool_result = await controller.orchestrator.execute_step(
        step=step,
        permission_decision=decision,
        context=ExecutionContext(
            request_id="req_resumed",
            session_id=session_id,
            task_id=approved_item.task_id,
            step_id="step_1",
            confirmation_id=conf_id,
            overwrite_authorized=True,
        ),
    )


    assert tool_result.success is True
    assert tool_result.status.value == "SUCCESS"
    assert tool_result.data["overwritten"] is True

    # 6. Disk Verification: Destination NOW contains the new source content!
    assert dst.read_text(encoding="utf-8") == "NEW_CONTENT_FROM_SOURCE"
    assert src.read_text(encoding="utf-8") == "NEW_CONTENT_FROM_SOURCE"


@pytest.mark.asyncio
async def test_agent_controller_collision_user_rejection_leaves_disk_untouched(tmp_path: Path):
    """When user rejects confirmation, no mutation occurs on disk."""
    src = tmp_path / "reject_source.txt"
    dst = tmp_path / "reject_target.txt"

    src.write_text("NEW_REJECTED_SOURCE", encoding="utf-8")
    dst.write_text("SAFE_ORIGINAL_TARGET", encoding="utf-8")

    from mj.persistence.database import init_database
    await init_database()

    controller = AgentController()

    session_id = "test_sess_reject_1"

    prompt = f"move file {src} to {dst}"
    result: AgentResult = await controller.handle_user_request(prompt, session_id=session_id)

    assert result.status == AgentStatus.WAITING_CONFIRMATION
    conf_id = result.metadata.get("confirmation_id")
    assert conf_id is not None

    # User Rejects Confirmation
    db_manager = get_db_manager()
    async with db_manager.session() as db:
        conf_service = ConfirmationService(db)
        rejected_item = await conf_service.reject_confirmation(conf_id, resolved_by="user", reason="User cancelled")
        assert rejected_item.status == ConfirmationStatus.REJECTED

    # Verify PermissionEngine denies execution for rejected confirmation
    from mj.security.evaluator import PermissionEngine
    from mj.security.models import PermissionDecisionType, PermissionEvaluationInput

    perm_engine = PermissionEngine()
    eval_input = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(dst),
        action_arguments={"operation": "move", "source": str(src), "destination": str(dst)},
        task_id="task_rejected_1",
        existing_confirmation=rejected_item,
    )
    decision = perm_engine.evaluate(eval_input)
    assert decision.decision == PermissionDecisionType.DENY

    # Verify disk remained untouched
    assert dst.read_text(encoding="utf-8") == "SAFE_ORIGINAL_TARGET"
    assert src.read_text(encoding="utf-8") == "NEW_REJECTED_SOURCE"
