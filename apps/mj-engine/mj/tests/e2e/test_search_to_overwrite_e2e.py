"""Search to Overwrite E2E Integration Lifecycle Test."""

from pathlib import Path

import pytest

from mj.confirmation.service import ConfirmationService
from mj.domain.enums import ConfirmationStatus
from mj.domain.task import TaskStep
from mj.domain.tool import ToolCall
from mj.execution.models import ExecutionContext
from mj.execution.orchestrator import ActionOrchestrator
from mj.persistence.database import get_db_manager, init_database
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionEvaluationInput
from mj.tools.system.search_files import SearchFilesTool


@pytest.mark.asyncio
async def test_search_to_overwrite_e2e_lifecycle(tmp_path: Path):
    """E2E workflow: Search for file -> Detect collision at destination -> Confirm overwrite -> Verified execution."""
    await init_database()

    # 1. Setup Files
    search_dir = tmp_path / "search_root"
    search_dir.mkdir(parents=True, exist_ok=True)
    source_file = search_dir / "financial_q4_report.xlsx"
    source_file.write_text("LATEST_FINANCIAL_Q4_DATA", encoding="utf-8")

    dest_dir = tmp_path / "archive"
    dest_dir.mkdir(parents=True, exist_ok=True)
    existing_dest_file = dest_dir / "financial_q4_report.xlsx"
    existing_dest_file.write_text("OLD_STALE_FINANCIAL_DATA", encoding="utf-8")

    ctx = ExecutionContext(request_id="e2e_req_1", session_id="e2e_sess_1")

    # 2. Phase 2.6: Search for the source file
    search_tool = SearchFilesTool()
    search_res = await search_tool.execute(
        ctx,
        {"query": "financial_q4", "scope": str(search_dir)},
    )
    assert search_res["total_matches"] >= 1
    found_path = search_res["results"][0]["path"]


    assert Path(found_path).resolve() == source_file.resolve()

    # 3. Request Overwrite: Target destination already exists
    perm_engine = PermissionEngine()
    eval_input = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(existing_dest_file),
        action_arguments={
            "operation": "copy",
            "source": found_path,
            "destination": str(existing_dest_file),
        },
        task_id="e2e_task_1",
    )
    perm_decision = perm_engine.evaluate(eval_input)
    assert perm_decision.requires_confirmation is True
    assert "already exists" in perm_decision.reason

    # 4. User Approves Confirmation
    db_manager = get_db_manager()
    async with db_manager.session() as db:
        conf_service = ConfirmationService(db)
        from mj.confirmation.models import ConfirmationCreateRequest

        conf_item = await conf_service.request_confirmation(
            ConfirmationCreateRequest(
                tool_name="system.file_operations",
                title="Confirm Overwrite",
                description=perm_decision.reason,
                target=str(existing_dest_file),
                arguments={
                    "operation": "copy",
                    "source": found_path,
                    "destination": str(existing_dest_file),
                },
                task_id="e2e_task_1",
                step_id="step_1",
            )
        )
        approved_item = await conf_service.approve_confirmation(conf_item.confirmation_id, resolved_by="user")
        assert approved_item.status == ConfirmationStatus.APPROVED

    # 5. Permission re-evaluation with approved confirmation
    eval_input_approved = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(existing_dest_file),
        action_arguments={
            "operation": "copy",
            "source": found_path,
            "destination": str(existing_dest_file),
        },
        task_id="e2e_task_1",
        existing_confirmation=approved_item,
    )
    approved_decision = perm_engine.evaluate(eval_input_approved)
    assert approved_decision.decision.value == "ALLOW"

    # 6. Execute through ActionOrchestrator
    orchestrator = ActionOrchestrator(permission_engine=perm_engine)
    step = TaskStep(
        step_id="step_1",
        task_id="e2e_task_1",
        sequence=0,
        description="Execute approved copy overwrite",
        tool_call=ToolCall(
            call_id="call_e2e_1",
            tool_name="system.file_operations",
            arguments={
                "operation": "copy",
                "source": found_path,
                "destination": str(existing_dest_file),
            },
            task_id="e2e_task_1",
            step_id="step_1",
        ),
    )

    exec_result = await orchestrator.execute_step(
        step=step,
        permission_decision=approved_decision,
        context=ExecutionContext(
            request_id="e2e_req_2",
            session_id="e2e_sess_1",
            task_id="e2e_task_1",
            step_id="step_1",
            confirmation_id=approved_item.confirmation_id,
            overwrite_authorized=True,
        ),
    )

    assert exec_result.success is True
    assert exec_result.data["overwritten"] is True

    # 7. Final Real Disk Content Verification
    assert existing_dest_file.read_text(encoding="utf-8") == "LATEST_FINANCIAL_Q4_DATA"
    assert source_file.read_text(encoding="utf-8") == "LATEST_FINANCIAL_Q4_DATA"
