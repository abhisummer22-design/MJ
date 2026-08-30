"""Comprehensive Unit Test Suite for Phase 2.12 Controlled File Operations."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mj.agent.controller import AgentController
from mj.domain.enums import RiskLevel, VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.errors import (
    PermissionDeniedExecutionError,
    ToolArgumentInvalidError,
)
from mj.execution.models import ExecutionContext
from mj.security.risk import DEFAULT_TOOL_POLICIES, assess_tool_risk
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.file_operations import (
    CopyFileTool,
    DeleteFileTool,
    FileOperationsTool,
    MoveFileTool,
    RenameFileTool,
)
from mj.tools.system.files.errors import (
    DestinationAlreadyExistsError,
    DestinationParentNotFoundError,
    DirectoryNotEmptyError,
    FileOperationTimeoutError,
    FileOperationVerificationFailedError,
    InvalidPathError,
    PathTraversalError,
    SourceAndDestinationSameError,
    SourceNotFoundError,
)
from mj.tools.system.files.models import (
    FileOperationArgs,
    FileOperationResultData,
    FileOperationStatus,
    FileOperationType,
)
from mj.tools.system.files.provider import (
    FakeFileOperationProvider,
    NativeFileOperationProvider,
)
from mj.tools.system.files.service import FileOperationService
from mj.tools.system.files.validator import FileOperationValidator
from mj.tools.system.files.verifier import FileOperationVerifier
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import FileOperationVerificationStrategy

# ==========================================
# 1. Models & Enums Tests
# ==========================================


def test_file_operation_type_enum_values():
    """Verify all 4 core file operations exist in enum."""
    assert FileOperationType.RENAME.value == "rename"
    assert FileOperationType.COPY.value == "copy"
    assert FileOperationType.MOVE.value == "move"
    assert FileOperationType.DELETE.value == "delete"


def test_file_operation_status_enum_values():
    """Verify FileOperationStatus enum values."""
    assert FileOperationStatus.COMPLETED.value == "COMPLETED"
    assert FileOperationStatus.FAILED.value == "FAILED"
    assert FileOperationStatus.AWAITING_CONFIRMATION.value == "AWAITING_CONFIRMATION"
    assert FileOperationStatus.CANCELLED.value == "CANCELLED"
    assert FileOperationStatus.DRY_RUN.value == "DRY_RUN"


def test_file_operation_args_normalization():
    """Verify alias mapping and path normalization in FileOperationArgs."""
    # Aliases
    a1 = FileOperationArgs(operation="ren", source="report.txt", destination="final.txt")
    assert a1.operation == FileOperationType.RENAME

    a2 = FileOperationArgs(operation="cp", src="report.pdf", dest="Documents")
    assert a2.operation == FileOperationType.COPY
    assert a2.source == "report.pdf"
    assert a2.destination == "Documents"

    a3 = FileOperationArgs(operation="shift", path="folder_a", target_path="folder_b")
    assert a3.operation == FileOperationType.MOVE

    a4 = FileOperationArgs(operation="hatao", file="temp.log")
    assert a4.operation == FileOperationType.DELETE
    assert a4.destination is None


def test_file_operation_args_invalid_operation():
    """Reject invalid operation strings."""
    with pytest.raises(ValueError, match="Input should be"):
        FileOperationArgs(operation="format_drive", source="test.txt")


def test_file_operation_result_data_serialization():
    """Verify FileOperationResultData serializes and contains all observation fields."""
    res = FileOperationResultData(
        operation="rename",
        source="C:/test/old.txt",
        destination="C:/test/new.txt",
        source_exists_before=True,
        source_exists_after=False,
        destination_exists_after=True,
        is_directory=False,
        size_bytes=512,
        status="COMPLETED",
        verified=True,
        message="Renamed successfully",
    )
    dump = res.model_dump()
    assert dump["operation"] == "rename"
    assert dump["source_exists_before"] is True
    assert dump["source_exists_after"] is False
    assert dump["destination_exists_after"] is True
    assert dump["verified"] is True


# ==========================================
# 2. Path Validation & Security Tests
# ==========================================


def test_validator_source_not_found(tmp_path: Path):
    """Validator raises SourceNotFoundError when source path does not exist."""
    validator = FileOperationValidator()
    nonexistent = str(tmp_path / "ghost_file.txt")
    with pytest.raises(SourceNotFoundError):
        validator.validate_operation(FileOperationType.RENAME, source_raw=nonexistent, destination_raw="new.txt")


def test_validator_same_path_detection(tmp_path: Path):
    """Validator raises SourceAndDestinationSameError when source == destination."""
    validator = FileOperationValidator()
    f = tmp_path / "same.txt"
    f.write_text("content", encoding="utf-8")

    with pytest.raises(SourceAndDestinationSameError):
        validator.validate_operation(FileOperationType.RENAME, source_raw=str(f), destination_raw=str(f))


def test_validator_destination_already_exists(tmp_path: Path):
    """Validator raises DestinationAlreadyExistsError when destination exists without force."""
    validator = FileOperationValidator()
    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_text("source", encoding="utf-8")
    dst.write_text("destination", encoding="utf-8")

    with pytest.raises(DestinationAlreadyExistsError):
        validator.validate_operation(FileOperationType.RENAME, source_raw=str(src), destination_raw=str(dst), force=False)


def test_validator_destination_parent_not_found(tmp_path: Path):
    """Validator raises DestinationParentNotFoundError when destination parent directory is missing."""
    validator = FileOperationValidator()
    src = tmp_path / "src.txt"
    src.write_text("source", encoding="utf-8")
    dst = tmp_path / "missing_folder" / "nested" / "dst.txt"

    with pytest.raises(DestinationParentNotFoundError):
        validator.validate_operation(FileOperationType.MOVE, source_raw=str(src), destination_raw=str(dst))


def test_validator_path_traversal_rejection():
    """Validator raises PathTraversalError for explicit '..' traversal segments."""
    validator = FileOperationValidator()
    with pytest.raises(PathTraversalError):
        validator.resolve_path("../secret.txt")

    with pytest.raises(PathTraversalError):
        validator.resolve_path("Downloads/../../Windows")


def test_validator_forbidden_chars_rejection():
    """Validator raises InvalidPathError for command injection characters."""
    validator = FileOperationValidator()
    with pytest.raises(InvalidPathError):
        validator.resolve_path("test.txt && whoami")

    with pytest.raises(InvalidPathError):
        validator.resolve_path("test.txt; rm -rf /")

    with pytest.raises(InvalidPathError):
        validator.resolve_path("test.txt | powershell")


def test_validator_protected_paths_protection():
    """Validator raises ProtectedPathError for system critical directories and root drives."""
    validator = FileOperationValidator()
    assert validator.is_protected_path(Path("C:/Windows")) is True
    assert validator.is_protected_path(Path("C:/Windows/System32")) is True
    assert validator.is_protected_path(Path("C:/Program Files")) is True
    assert validator.is_protected_path(Path("C:/pagefile.sys")) is True
    assert validator.is_protected_path(Path("C:/")) is True


def test_validator_non_empty_directory_delete(tmp_path: Path):
    """Validator raises DirectoryNotEmptyError when attempting to delete a directory containing files."""
    validator = FileOperationValidator()
    d = tmp_path / "non_empty_dir"
    d.mkdir()
    child = d / "child.txt"
    child.write_text("data", encoding="utf-8")

    with pytest.raises(DirectoryNotEmptyError):
        validator.validate_operation(FileOperationType.DELETE, source_raw=str(d))


# ==========================================
# 3. Provider & Verifier Tests (Fake & Native)
# ==========================================


@pytest.mark.asyncio
async def test_fake_provider_operations():
    """Verify FakeFileOperationProvider rename, copy, move, and delete."""
    fake_fs = {
        "c:/test/report.txt": b"Report Content",
        "c:/test/empty_folder": {},
    }
    provider = FakeFileOperationProvider(initial_files=fake_fs)

    # 1. Rename
    r_res = await provider.rename(Path("C:/test/report.txt"), Path("C:/test/final.txt"))
    assert r_res.status == "COMPLETED"
    assert "c:/test/final.txt" in provider.files
    assert "c:/test/report.txt" not in provider.files

    # 2. Copy
    c_res = await provider.copy(Path("C:/test/final.txt"), Path("C:/test/backup.txt"))
    assert c_res.status == "COMPLETED"
    assert "c:/test/final.txt" in provider.files
    assert "c:/test/backup.txt" in provider.files

    # 3. Move
    m_res = await provider.move(Path("C:/test/backup.txt"), Path("C:/test/moved.txt"))
    assert m_res.status == "COMPLETED"
    assert "c:/test/backup.txt" not in provider.files
    assert "c:/test/moved.txt" in provider.files

    # 4. Delete
    d_res = await provider.delete(Path("C:/test/moved.txt"))
    assert d_res.status == "COMPLETED"
    assert "c:/test/moved.txt" not in provider.files


@pytest.mark.asyncio
async def test_native_provider_real_disk_operations(tmp_path: Path):
    """Verify NativeFileOperationProvider performing real local filesystem operations."""
    provider = NativeFileOperationProvider()

    # Create test source
    src = tmp_path / "native_test.txt"
    src.write_text("Hello MJ Native", encoding="utf-8")

    # 1. Rename
    renamed = tmp_path / "native_renamed.txt"
    r_res = await provider.rename(src, renamed)
    assert r_res.status == "COMPLETED"
    assert not src.exists()
    assert renamed.exists()

    # 2. Copy
    copied = tmp_path / "native_copied.txt"
    c_res = await provider.copy(renamed, copied)
    assert c_res.status == "COMPLETED"
    assert renamed.exists()
    assert copied.exists()
    assert copied.read_text(encoding="utf-8") == "Hello MJ Native"

    # 3. Move
    moved = tmp_path / "native_moved.txt"
    m_res = await provider.move(copied, moved)
    assert m_res.status == "COMPLETED"
    assert not copied.exists()
    assert moved.exists()

    # 4. Delete
    d_res = await provider.delete(moved)
    assert d_res.status == "COMPLETED"
    assert not moved.exists()


@pytest.mark.asyncio
async def test_verifier_convergence_success(tmp_path: Path):
    """FileOperationVerifier succeeds when post-condition matches."""
    verifier = FileOperationVerifier()
    src = tmp_path / "v_src.txt"
    dst = tmp_path / "v_dst.txt"
    dst.write_text("verified", encoding="utf-8")

    v_ok, evidence = await verifier.verify_operation(FileOperationType.RENAME, source=src, destination=dst)
    assert v_ok is True
    assert "Rename verified" in evidence


@pytest.mark.asyncio
async def test_verifier_convergence_failure(tmp_path: Path):
    """FileOperationVerifier raises FileOperationVerificationFailedError when post-condition fails."""
    verifier = FileOperationVerifier()
    src = tmp_path / "still_exists.txt"
    src.write_text("data", encoding="utf-8")
    dst = tmp_path / "never_created.txt"

    with pytest.raises(FileOperationVerificationFailedError):
        await verifier.verify_operation(FileOperationType.RENAME, source=src, destination=dst, retries=1)


# ==========================================
# 4. Service Layer Tests
# ==========================================


@pytest.mark.asyncio
async def test_service_dry_run_simulation(tmp_path: Path):
    """FileOperationService returns dry-run plan without mutating filesystem."""
    src = tmp_path / "plan_src.txt"
    src.write_text("data", encoding="utf-8")
    dst = tmp_path / "plan_dst.txt"

    service = FileOperationService()
    res = await service.execute_action(
        operation=FileOperationType.RENAME,
        source=str(src),
        destination=str(dst),
        dry_run=True,
    )
    assert res.status == "DRY_RUN"
    assert res.verified is True
    assert "[Dry-Run]" in res.message
    # Filesystem untouched
    assert src.exists()
    assert not dst.exists()


@pytest.mark.asyncio
async def test_service_timeout_handling(tmp_path: Path):
    """FileOperationService raises FileOperationTimeoutError when timeout exceeded."""
    src = tmp_path / "timeout_src.txt"
    src.write_text("data", encoding="utf-8")
    dst = tmp_path / "timeout_dst.txt"

    service = FileOperationService()
    with (
        patch.object(service, "_dispatch_operation", side_effect=TimeoutError),
        pytest.raises(FileOperationTimeoutError),
    ):
        await service.execute_action(
            operation=FileOperationType.RENAME,
            source=str(src),
            destination=str(dst),
            timeout_seconds=0.01,
        )



# ==========================================
# 5. Tool Classes & Tool Registry Tests
# ==========================================


@pytest.mark.asyncio
async def test_file_operations_tool_execute_success(tmp_path: Path):
    """FileOperationsTool executes and returns structured dictionary."""
    src = tmp_path / "tool_src.txt"
    src.write_text("tool content", encoding="utf-8")
    dst = tmp_path / "tool_renamed.txt"

    tool = FileOperationsTool()
    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")

    res = await tool.execute(
        ctx,
        {"operation": "rename", "source": str(src), "destination": str(dst)},
    )
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert res["operation"] == "rename"
    assert not src.exists()
    assert dst.exists()


@pytest.mark.asyncio
async def test_file_operations_tool_error_mapping(tmp_path: Path):
    """FileOperationsTool correctly maps domain errors to execution errors."""
    tool = FileOperationsTool()
    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")

    # Missing source -> ToolArgumentInvalidError
    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"operation": "rename", "source": str(tmp_path / "missing.txt"), "destination": "dst.txt"})

    # Protected path -> PermissionDeniedExecutionError
    with pytest.raises(PermissionDeniedExecutionError):
        await tool.execute(ctx, {"operation": "delete", "source": "C:/Windows/System32"})


@pytest.mark.asyncio
async def test_convenience_tools_execution(tmp_path: Path):
    """Verify RenameFileTool, CopyFileTool, MoveFileTool, DeleteFileTool convenience wrappers."""
    ctx = ExecutionContext(request_id="r1", session_id="s1", task_id="t1")

    # 1. Rename
    s1 = tmp_path / "conv_ren.txt"
    s1.write_text("data", encoding="utf-8")
    d1 = tmp_path / "conv_ren_done.txt"
    ren_tool = RenameFileTool()
    r_res = await ren_tool.execute(ctx, {"source": str(s1), "destination": str(d1)})
    assert r_res["operation"] == "rename"
    assert d1.exists()

    # 2. Copy
    d2 = tmp_path / "conv_copy_done.txt"
    copy_tool = CopyFileTool()
    c_res = await copy_tool.execute(ctx, {"source": str(d1), "destination": str(d2)})
    assert c_res["operation"] == "copy"
    assert d2.exists()

    # 3. Move
    d3 = tmp_path / "conv_move_done.txt"
    move_tool = MoveFileTool()
    m_res = await move_tool.execute(ctx, {"source": str(d2), "destination": str(d3)})
    assert m_res["operation"] == "move"
    assert not d2.exists()
    assert d3.exists()

    # 4. Delete
    del_tool = DeleteFileTool()
    del_res = await del_tool.execute(ctx, {"source": str(d3)})
    assert del_res["operation"] == "delete"
    assert not d3.exists()


def test_tool_registry_and_risk_policies():
    """Verify file operation tools are registered in default registry and have correct risk levels."""
    reg = get_default_tool_registry()

    assert reg.has("system.file_operations")
    assert reg.has("system.rename_file")
    assert reg.has("system.copy_file")
    assert reg.has("system.move_file")
    assert reg.has("system.delete_file")

    # Security risk policies
    assert DEFAULT_TOOL_POLICIES["system.file_operations"].risk_level == RiskLevel.MEDIUM
    assert DEFAULT_TOOL_POLICIES["system.rename_file"].risk_level == RiskLevel.MEDIUM
    assert DEFAULT_TOOL_POLICIES["system.copy_file"].risk_level == RiskLevel.MEDIUM
    assert DEFAULT_TOOL_POLICIES["system.move_file"].risk_level == RiskLevel.MEDIUM
    assert DEFAULT_TOOL_POLICIES["system.delete_file"].risk_level == RiskLevel.HIGH
    assert DEFAULT_TOOL_POLICIES["system.delete_file"].confirmation_required is True

    # Dynamic delete escalation
    r_del, _s_del, pol_del = assess_tool_risk("system.file_operations", text_or_target="delete report.txt")
    assert r_del == RiskLevel.HIGH

    assert pol_del.confirmation_required is True


# ==========================================
# 6. Verification Strategy Tests
# ==========================================


@pytest.mark.asyncio
async def test_file_operation_verification_strategy(tmp_path: Path):
    """FileOperationVerificationStrategy verifies disk mutations via SystemObserver."""
    strat = FileOperationVerificationStrategy()
    assert strat.supports("system.file_operations")
    assert strat.supports("system.rename_file")
    assert strat.supports("system.delete_file")

    src = tmp_path / "strat_old.txt"
    dst = tmp_path / "strat_new.txt"
    dst.write_text("verified content", encoding="utf-8")

    call = ToolCall(call_id="c1", tool_name="system.file_operations", arguments={"operation": "rename"})
    res = ToolResult(
        call_id="c1",
        tool_name="system.file_operations",
        success=True,
        data={"operation": "rename", "source": str(src), "destination": str(dst), "status": "COMPLETED", "verified": True},
    )
    observer = SystemObserver()
    v_res = await strat.verify(call, res, observer)

    assert v_res.status == VerificationStatus.VERIFIED
    assert v_res.verified is True


def test_verification_registry_contains_file_strategy():
    """VerificationRegistry includes FileOperationVerificationStrategy."""
    v_reg = get_default_verification_registry()
    strat = v_reg.get_strategy_for_tool("system.file_operations")
    assert isinstance(strat, FileOperationVerificationStrategy)


# ==========================================
# 7. Adapters Tests
# ==========================================


@pytest.mark.asyncio
async def test_fake_adapter_file_operations():
    """FakeSystemAdapter executes mock file_operations."""
    adapter = FakeSystemAdapter()
    res = await adapter.file_operations(operation="rename", source="report.txt", destination="final.txt")
    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["operation"] == "rename"


@pytest.mark.asyncio
async def test_windows_adapter_file_operations(tmp_path: Path):
    """WindowsAdapter delegates file_operations to FileOperationService."""
    adapter = WindowsAdapter()
    src = tmp_path / "win_adapter_src.txt"
    src.write_text("Windows Adapter Test", encoding="utf-8")
    dst = tmp_path / "win_adapter_dst.txt"

    res = await adapter.file_operations(operation="rename", source=str(src), destination=str(dst))
    assert res.success is True
    assert res.status == "COMPLETED"
    assert dst.exists()


# ==========================================
# 8. Agent Controller Intent Routing Tests
# ==========================================


def test_agent_controller_file_operations_intent_resolution():
    """AgentController correctly routes Hindi and English file operations requests."""
    controller = AgentController()
    route_mock = MagicMock()
    route_mock.target_capability = None

    # 1. Rename
    t1, a1 = controller._resolve_tool_and_args(route_mock, None, "report.txt ko final.txt rename karo")
    assert t1 == "system.file_operations"
    assert a1["operation"] == "rename"
    assert a1["source"] == "report.txt"
    assert a1["destination"] == "final.txt"

    # 2. Copy
    t2, a2 = controller._resolve_tool_and_args(route_mock, None, "report.pdf ko Documents mein copy karo")
    assert t2 == "system.file_operations"
    assert a2["operation"] == "copy"
    assert a2["source"] == "report.pdf"
    assert a2["destination"] == "Documents"

    # 3. Move
    t3, a3 = controller._resolve_tool_and_args(route_mock, None, "AIQA folder ko D drive mein move karo")
    assert t3 == "system.file_operations"
    assert a3["operation"] == "move"
    assert "AIQA" in a3["source"]

    # 4. Delete
    t4, a4 = controller._resolve_tool_and_args(route_mock, None, "test.txt delete karo")
    assert t4 == "system.file_operations"
    assert a4["operation"] == "delete"
    assert a4["source"] == "test.txt"
