"""Unit and Security Test Suite for Phase 2.12 Overwrite Safety Hardening."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import ConfirmationStatus, RiskLevel
from mj.execution.errors import (
    ToolArgumentInvalidError,
)
from mj.execution.models import ExecutionContext
from mj.security.confirmation import validate_confirmation_binding
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecisionType,
    PermissionEvaluationInput,
)
from mj.tools.system.file_operations import (
    DeleteFileTool,
    FileOperationsTool,
)
from mj.tools.system.files.errors import (
    DestinationAlreadyExistsError,
    ProtectedPathError,
)
from mj.tools.system.files.models import (
    FileOperationArgs,
    FileOperationType,
)
from mj.tools.system.files.service import FileOperationService
from mj.tools.system.files.validator import FileOperationValidator

# =========================================================================
# 1. Force Flag & Intent Extraction Tests
# =========================================================================


def test_force_flag_default_is_false():
    """Verify that default value of force in FileOperationArgs is strictly False."""
    args = FileOperationArgs(operation="copy", source="src.txt", destination="dst.txt")
    assert args.force is False
    assert args.overwrite_authorized is False


def test_llm_generated_force_true_does_not_authorize_overwrite(tmp_path: Path):
    """Verify that model-generated force=True is treated as intent only and does NOT authorize overwrite."""
    src = tmp_path / "model_src.txt"
    dst = tmp_path / "model_dst.txt"
    src.write_text("Source Data", encoding="utf-8")
    dst.write_text("Old Destination Data", encoding="utf-8")

    tool = FileOperationsTool()
    # Context without overwrite authorization (default)
    ctx = ExecutionContext(request_id="req_1", session_id="s1", overwrite_authorized=False)

    # LLM passes force=True in arguments
    with pytest.raises(ToolArgumentInvalidError, match="already exists"):
        import asyncio

        asyncio.run(
            tool.execute(
                ctx,
                {"operation": "copy", "source": str(src), "destination": str(dst), "force": True},
            )
        )

    # Verify destination was NOT mutated
    assert dst.read_text(encoding="utf-8") == "Old Destination Data"


def test_backend_overwrite_authorized_flag_allows_overwrite(tmp_path: Path):
    """Verify that backend overwrite_authorized=True in ExecutionContext allows overwrite."""
    src = tmp_path / "auth_src.txt"
    dst = tmp_path / "auth_dst.txt"
    src.write_text("Authorized New Content", encoding="utf-8")
    dst.write_text("Old Content", encoding="utf-8")

    tool = FileOperationsTool()
    # Context explicitly marked overwrite_authorized by backend confirmation
    ctx = ExecutionContext(request_id="req_2", session_id="s1", overwrite_authorized=True)

    import asyncio

    res = asyncio.run(
        tool.execute(
            ctx,
            {"operation": "copy", "source": str(src), "destination": str(dst)},
        )
    )
    assert res["status"] == "COMPLETED"
    assert res["overwritten"] is True
    assert dst.read_text(encoding="utf-8") == "Authorized New Content"
    assert src.read_text(encoding="utf-8") == "Authorized New Content"


# =========================================================================
# 2. Permission Engine & Policy Collision Gate Tests
# =========================================================================


def test_permission_engine_detects_collision_and_requires_confirmation(tmp_path: Path):
    """PermissionEngine intercepts destination collision and escalates to HIGH risk with confirmation required."""
    src = tmp_path / "perm_src.txt"
    dst = tmp_path / "perm_dst.txt"
    src.write_text("Source", encoding="utf-8")
    dst.write_text("Destination", encoding="utf-8")

    engine = PermissionEngine()
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(dst),
        action_arguments={"operation": "copy", "source": str(src), "destination": str(dst), "force": True},
    )

    decision = engine.evaluate(input_data)
    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH
    assert decision.requires_confirmation is True
    assert "already exists" in decision.reason


def test_permission_engine_allows_when_no_collision(tmp_path: Path):
    """PermissionEngine allows operation without confirmation when destination does not exist."""
    src = tmp_path / "no_col_src.txt"
    dst = tmp_path / "non_existent_dst.txt"
    src.write_text("Source", encoding="utf-8")

    engine = PermissionEngine()
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target=str(dst),
        action_arguments={"operation": "copy", "source": str(src), "destination": str(dst)},
    )

    decision = engine.evaluate(input_data)
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.requires_confirmation is False


# =========================================================================
# 3. Confirmation Binding & Integrity Tests
# =========================================================================


def test_confirmation_binding_valid():
    """Confirmation binding succeeds when task, tool, target, and arguments match."""
    conf = ConfirmationItem(
        confirmation_id="conf_1",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="C:/Test/dst.txt",
        arguments_summary={"operation": "copy", "source": "C:/Test/src.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_123",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )

    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="C:/Test/dst.txt",
        action_arguments={"operation": "copy", "source": "C:/Test/src.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_123",
        existing_confirmation=conf,
    )

    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is True
    assert "verified" in reason.lower()


def test_confirmation_binding_rejected_when_not_approved():
    """Confirmation binding fails if confirmation status is still PENDING or REJECTED."""
    conf = ConfirmationItem(
        confirmation_id="conf_pending",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="dst.txt",
        task_id="task_1",
        status=ConfirmationStatus.PENDING,
    )
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="dst.txt",
        task_id="task_1",
    )
    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is False
    assert "not in APPROVED state" in reason


def test_confirmation_binding_rejected_when_expired():
    """Confirmation binding fails if confirmation token has expired."""
    conf = ConfirmationItem(
        confirmation_id="conf_exp",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="dst.txt",
        task_id="task_1",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) - timedelta(seconds=10),
    )
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="dst.txt",
        task_id="task_1",
    )
    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is False
    assert "expired" in reason.lower()


def test_confirmation_binding_destination_change_protection():
    """Modifying destination path after confirmation invalidates authorization."""
    conf = ConfirmationItem(
        confirmation_id="conf_dest_mod",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="C:/Test/original_dst.txt",
        arguments_summary={
            "operation": "copy",
            "source": "C:/Test/src.txt",
            "destination": "C:/Test/original_dst.txt",
        },
        task_id="task_1",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="C:/Test/modified_dst.txt",
        action_arguments={
            "operation": "copy",
            "source": "C:/Test/src.txt",
            "destination": "C:/Test/modified_dst.txt",
        },
        task_id="task_1",
    )
    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is False
    assert "mismatch" in reason.lower()


def test_confirmation_binding_source_change_protection():
    """Modifying source path after confirmation invalidates authorization."""
    conf = ConfirmationItem(
        confirmation_id="conf_src_mod",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="C:/Test/dst.txt",
        arguments_summary={"operation": "copy", "source": "C:/Test/src_a.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_1",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="C:/Test/dst.txt",
        action_arguments={"operation": "copy", "source": "C:/Test/src_b.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_1",
    )
    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is False
    assert "mismatch" in reason.lower()


def test_confirmation_binding_operation_change_protection():
    """Attempting move with a copy approval is rejected."""
    conf = ConfirmationItem(
        confirmation_id="conf_op_mod",
        tool_name="system.file_operations",
        risk_level=RiskLevel.HIGH,
        title="Confirm overwrite",
        description="Overwrite",
        target="C:/Test/dst.txt",
        arguments_summary={"operation": "copy", "source": "C:/Test/src.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_1",
        status=ConfirmationStatus.APPROVED,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    input_data = PermissionEvaluationInput(
        tool_name="system.file_operations",
        target="C:/Test/dst.txt",
        action_arguments={"operation": "move", "source": "C:/Test/src.txt", "destination": "C:/Test/dst.txt"},
        task_id="task_1",
    )
    is_valid, reason = validate_confirmation_binding(conf, input_data)
    assert is_valid is False
    assert "mismatch" in reason.lower()


# =========================================================================
# 4. Operations Overwrite & Edge Cases (Rename, Copy, Move, Directory, Protected)
# =========================================================================


@pytest.mark.asyncio
async def test_rename_overwrite_lifecycle(tmp_path: Path):
    """Rename overwrite executes only when authorized."""
    src = tmp_path / "ren_src.txt"
    dst = tmp_path / "ren_dst.txt"
    src.write_text("New Renamed Data", encoding="utf-8")
    dst.write_text("Old Dest Data", encoding="utf-8")

    service = FileOperationService()

    # 1. Unauthorized -> Rejected
    with pytest.raises(DestinationAlreadyExistsError):
        await service.execute_action("rename", source=str(src), destination=str(dst), overwrite_authorized=False)
    assert dst.read_text(encoding="utf-8") == "Old Dest Data"
    assert src.exists()

    # 2. Authorized -> Succeeded
    res = await service.execute_action("rename", source=str(src), destination=str(dst), overwrite_authorized=True)
    assert res.status == "COMPLETED"
    assert res.overwritten is True
    assert not src.exists()
    assert dst.read_text(encoding="utf-8") == "New Renamed Data"


@pytest.mark.asyncio
async def test_move_overwrite_lifecycle(tmp_path: Path):
    """Move overwrite executes only when authorized."""
    src = tmp_path / "move_src.txt"
    dst = tmp_path / "move_dst.txt"
    src.write_text("New Moved Content", encoding="utf-8")
    dst.write_text("Old Existing Content", encoding="utf-8")

    service = FileOperationService()

    # 1. Unauthorized -> Rejected
    with pytest.raises(DestinationAlreadyExistsError):
        await service.execute_action("move", source=str(src), destination=str(dst), overwrite_authorized=False)
    assert dst.read_text(encoding="utf-8") == "Old Existing Content"
    assert src.exists()

    # 2. Authorized -> Succeeded
    res = await service.execute_action("move", source=str(src), destination=str(dst), overwrite_authorized=True)
    assert res.status == "COMPLETED"
    assert res.overwritten is True
    assert not src.exists()
    assert dst.read_text(encoding="utf-8") == "New Moved Content"


@pytest.mark.asyncio
async def test_directory_collision_rejected_even_with_overwrite_authorized(tmp_path: Path):
    """Directory collision is rejected to prevent destructive directory merges."""
    src = tmp_path / "src_folder"
    src.mkdir()
    dst = tmp_path / "dst_folder"
    dst.mkdir()

    service = FileOperationService()
    with pytest.raises(DestinationAlreadyExistsError, match="existing directory"):
        await service.execute_action("rename", source=str(src), destination=str(dst), overwrite_authorized=True)


@pytest.mark.asyncio
async def test_protected_path_blocked_even_with_overwrite_authorized():
    """Protected system directories (e.g. C:/Windows) cannot be overwritten even if overwrite_authorized is True."""
    validator = FileOperationValidator()
    with pytest.raises(ProtectedPathError):
        validator.validate_operation(
            FileOperationType.COPY,
            source_raw="C:/Windows/System32/drivers/etc/hosts",
            destination_raw="C:/Windows",
            overwrite_authorized=True,
        )


@pytest.mark.asyncio
async def test_delete_safety_remains_unchanged(tmp_path: Path):
    """Delete tool continues to enforce HIGH risk confirmation and does not allow overwrite concepts."""
    target = tmp_path / "del_target.txt"
    target.write_text("Delete Me", encoding="utf-8")

    tool = DeleteFileTool()
    assert tool.risk_level == RiskLevel.HIGH

    ctx = ExecutionContext(request_id="del_1", session_id="s1")
    res = await tool.execute(ctx, {"source": str(target)})
    assert res["status"] == "COMPLETED"
    assert not target.exists()
