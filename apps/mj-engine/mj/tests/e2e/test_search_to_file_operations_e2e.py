"""End-to-End Test: Search (Phase 2.6) to Controlled File Operations (Phase 2.12)."""

from pathlib import Path
import pytest

from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.file_operations import FileOperationsTool
from mj.tools.system.search_files import SearchFilesTool
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import FileOperationVerificationStrategy


@pytest.mark.asyncio
async def test_search_to_file_operations_lifecycle_e2e(tmp_path: Path):
    """Verify complete end-to-end lifecycle: Search -> Found Path -> Copy -> Rename -> Move -> Delete -> Verifications."""
    # 1. Setup Test Filesystem
    search_dir = tmp_path / "FinanceDocs"
    search_dir.mkdir(parents=True, exist_ok=True)
    target_file = search_dir / "quarterly_financial_2026.docx"
    target_file.write_text("Confidential Q3 Financial Records", encoding="utf-8")

    archive_dir = tmp_path / "Archive"
    archive_dir.mkdir(parents=True, exist_ok=True)

    ctx = ExecutionContext(request_id="e2e_req_1", session_id="e2e_sess_1", task_id="e2e_task_1")
    reg = get_default_tool_registry()
    v_reg = get_default_verification_registry()
    observer = SystemObserver()

    # 2. Step 1: Search using Phase 2.6 SearchFilesTool
    search_tool = reg.get("system.search_files")
    assert isinstance(search_tool, SearchFilesTool)

    search_raw = await search_tool.execute(ctx, {"query": "quarterly_financial", "scope": str(search_dir)})
    assert search_raw["total_matches"] >= 1
    found_item = search_raw["results"][0]
    found_path = found_item["path"]
    assert Path(found_path).exists()
    assert Path(found_path).name == "quarterly_financial_2026.docx"



    # 3. Step 2: Feed Search Result Path into Phase 2.12 FileOperationsTool (COPY)
    file_ops_tool = reg.get("system.file_operations")
    assert isinstance(file_ops_tool, FileOperationsTool)

    backup_copy = search_dir / "quarterly_backup.docx"
    copy_res = await file_ops_tool.execute(
        ctx,
        {"operation": "copy", "source": found_path, "destination": str(backup_copy)},
    )
    assert copy_res["status"] == "COMPLETED"
    assert copy_res["verified"] is True
    assert Path(found_path).exists()
    assert backup_copy.exists()

    # Verify Copy with FileOperationVerificationStrategy
    v_strat = v_reg.get_strategy_for_tool("system.file_operations")
    assert isinstance(v_strat, FileOperationVerificationStrategy)
    t_call = ToolCall(call_id="c_copy", tool_name="system.file_operations", arguments={"operation": "copy"})
    t_res = ToolResult(call_id="c_copy", tool_name="system.file_operations", success=True, data=copy_res)
    ver_copy = await v_strat.verify(t_call, t_res, observer)
    assert ver_copy.verified is True

    # 4. Step 3: Rename Backup Copy
    renamed_doc = search_dir / "financial_audit_final.docx"
    rename_res = await file_ops_tool.execute(
        ctx,
        {"operation": "rename", "source": str(backup_copy), "destination": str(renamed_doc)},
    )
    assert rename_res["status"] == "COMPLETED"
    assert not backup_copy.exists()
    assert renamed_doc.exists()

    # 5. Step 4: Move Renamed File to Archive Directory
    archived_dest = archive_dir / "financial_audit_final.docx"
    move_res = await file_ops_tool.execute(
        ctx,
        {"operation": "move", "source": str(renamed_doc), "destination": str(archive_dir)},
    )
    assert move_res["status"] == "COMPLETED"
    assert not renamed_doc.exists()
    assert archived_dest.exists()

    # 6. Step 5: Delete Archived File
    del_res = await file_ops_tool.execute(
        ctx,
        {"operation": "delete", "source": str(archived_dest)},
    )
    assert del_res["status"] == "COMPLETED"
    assert not archived_dest.exists()

    # Verify Delete with Verification Strategy
    t_call_del = ToolCall(call_id="c_del", tool_name="system.file_operations", arguments={"operation": "delete"})
    t_res_del = ToolResult(call_id="c_del", tool_name="system.file_operations", success=True, data=del_res)
    ver_del = await v_strat.verify(t_call_del, t_res_del, observer)
    assert ver_del.verified is True
