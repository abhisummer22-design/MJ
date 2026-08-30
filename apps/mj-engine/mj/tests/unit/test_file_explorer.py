"""Comprehensive unit, normalization, security, and verification tests for File Explorer / My Computer Control (Phase 2.4)."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

from mj.domain.enums import RiskLevel, VerificationStatus
from mj.execution.errors import ToolArgumentInvalidError
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.locations.errors import (
    FileExplorerOpenFailedError,
    InvalidLocationError,
    LocationErrorCode,
    LocationVerificationFailedError,
)
from mj.tools.system.locations.launcher import LocationLauncher
from mj.tools.system.locations.models import (
    LocationRecord,
    OpenLocationArgs,
    TargetType,
)
from mj.tools.system.locations.resolver import LocationResolver
from mj.tools.system.locations.validator import LocationTargetValidator
from mj.tools.system.locations.verifier import LocationLaunchVerifier
from mj.tools.system.open_location import (
    OpenSystemLocationTool,
)
from mj.verification.models import VerificationResult

# ==========================================
# 1. Target Resolution Tests
# ==========================================


def test_resolver_file_explorer_target():
    """Resolve File Explorer root queries and aliases."""
    resolver = LocationResolver()
    for q in ["file_explorer", "File Explorer", "explorer", "file-explorer", "File Explorer kholo"]:
        res = resolver.resolve(q)
        assert res.resolved is True
        assert res.record is not None
        assert res.record.target_type == TargetType.FILE_EXPLORER
        assert res.record.display_name == "File Explorer"
        assert res.record.is_virtual is True
        assert res.record.resolved_path == ""


def test_resolver_this_pc_target():
    """Resolve This PC / My Computer queries and aliases."""
    resolver = LocationResolver()
    for q in ["this_pc", "This PC", "my computer", "My Computer kholo", "this pc open karo", "my_computer"]:
        res = resolver.resolve(q)
        assert res.resolved is True
        assert res.record is not None
        assert res.record.target_type == TargetType.THIS_PC
        assert res.record.display_name == "This PC"
        assert res.record.is_virtual is True
        assert (
            "shell:::{20D04FE0-AEA1069" in res.record.resolved_path or "{20D04FE0-3AEA-1069" in res.record.resolved_path
        )


def test_resolver_drive_targets():
    """Resolve drive queries with various normalizations."""
    resolver = LocationResolver()
    # C drive exists on all Windows machines
    for q in ["C:", "c:", "C", "C drive", "c drive kholo", "drive C", "C:\\"]:
        res = resolver.resolve(q)
        assert res.resolved is True
        assert res.record is not None
        assert res.record.target_type == TargetType.DRIVE
        assert res.record.display_name == "C: Drive"
        assert res.record.resolved_path == "C:\\"


def test_resolver_known_folders():
    """Resolve standard Windows user directories."""
    resolver = LocationResolver()
    knowns = ["downloads", "documents", "desktop", "pictures", "music", "videos", "temp"]
    for k in knowns:
        res = resolver.resolve(k)
        assert res.resolved is True
        assert res.record is not None
        assert res.record.target_type == TargetType.KNOWN_FOLDER
        assert Path(res.record.resolved_path).exists()


def test_resolver_valid_directory_path():
    """Resolve direct absolute folder path on filesystem."""
    resolver = LocationResolver()
    temp_dir = tempfile.gettempdir()
    res = resolver.resolve(temp_dir)
    assert res.resolved is True
    assert res.record is not None
    assert res.record.target_type == TargetType.PATH
    assert Path(res.record.resolved_path).exists()


def test_resolver_nonexistent_directory():
    """Querying non-existent folder returns LOCATION_NOT_FOUND."""
    resolver = LocationResolver()
    res = resolver.resolve("C:\\NonExistent_Folder_XYZ_999999")
    assert res.resolved is False
    assert res.error_code == LocationErrorCode.LOCATION_NOT_FOUND


def test_resolver_nonexistent_drive():
    """Querying non-existent drive on Windows returns DRIVE_NOT_FOUND."""
    if sys.platform != "win32":
        pytest.skip("Windows platform required for drive existence check")
    resolver = LocationResolver()
    res = resolver.resolve("Z:")
    # If Z: does not exist on host
    if not os.path.exists("Z:\\"):
        assert res.resolved is False
        assert res.error_code == LocationErrorCode.DRIVE_NOT_FOUND


# ==========================================
# 2. Normalization Tests
# ==========================================


@pytest.mark.parametrize(
    ("raw_query", "expected_drive"),
    [
        ("C", "C:\\"),
        ("c", "C:\\"),
        ("C:", "C:\\"),
        ("c:", "C:\\"),
        ("C drive", "C:\\"),
        ("c drive kholo", "C:\\"),
        ("drive c", "C:\\"),
        ("C:\\", "C:\\"),
    ],
)
def test_drive_normalization(raw_query: str, expected_drive: str):
    """Normalize drive representations to uppercase root path."""
    resolver = LocationResolver()
    res = resolver.resolve(raw_query)
    assert res.resolved is True
    assert res.record is not None
    assert res.record.resolved_path == expected_drive


@pytest.mark.parametrize(
    "raw_query",
    [
        "this pc",
        "THIS PC",
        "this_pc",
        "This PC open karo",
        "my computer",
        "My Computer kholo",
        "my_computer",
    ],
)
def test_this_pc_normalization(raw_query: str):
    """Normalize This PC / My Computer variations."""
    resolver = LocationResolver()
    res = resolver.resolve(raw_query)
    assert res.resolved is True
    assert res.record is not None
    assert res.record.target_type == TargetType.THIS_PC


# ==========================================
# 3. Security & Validation Tests
# ==========================================


@pytest.mark.parametrize(
    "injected_query",
    [
        "C:\\test & whoami",
        "Downloads; dir",
        "C:\\foo | powershell",
        "Documents && calc.exe",
        "Desktop `whoami`",
        "Downloads > output.txt",
        "C:\\test\nwhoami",
        "C:\\test\rcalc",
        "$env:USERPROFILE",
    ],
)
def test_injection_characters_rejected(injected_query: str):
    """Command separator and redirection characters are rejected with InvalidLocationError."""
    resolver = LocationResolver()
    with pytest.raises(InvalidLocationError) as exc_info:
        resolver.resolve(injected_query)
    assert "forbidden" in str(exc_info.value).lower()


def test_validator_rejects_executable_binaries():
    """Location validator prohibits launching executable binary files."""
    validator = LocationTargetValidator()
    rec = LocationRecord(
        target_type=TargetType.PATH,
        name="notepad.exe",
        raw_input="notepad.exe",
        normalized_target="notepad.exe",
        resolved_path=r"C:\Windows\System32\notepad.exe",
        display_name="Notepad",
        is_virtual=False,
    )
    with pytest.raises(InvalidLocationError) as exc_info:
        validator.validate(rec)
    assert "executable" in str(exc_info.value).lower()


def test_open_location_args_schema_validation():
    """OpenLocationArgs schema rejects empty inputs and injection strings."""
    with pytest.raises(ValueError, match="Target location must be provided"):
        OpenLocationArgs.model_validate({"target": ""})

    with pytest.raises(ValueError, match="forbidden command separator"):
        OpenLocationArgs.model_validate({"target": "Downloads; rm -rf"})

    args = OpenLocationArgs.model_validate({"path": "C:\\Windows"})
    assert args.target == "C:\\Windows"


# ==========================================
# 4. Windows Adapter & Launcher Tests (Mocked)
# ==========================================


class MockAlwaysVerifiedVerifier(LocationLaunchVerifier):
    """Mock verifier returning verified status."""

    async def verify_location_opened(
        self, record: LocationRecord, pid: int | None, launch_timestamp: float, timeout_seconds: float | None = None
    ) -> VerificationResult:
        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Mock File Explorer verified for '{record.display_name}'.",
            expected=f"Explorer at '{record.display_name}'",
            actual="Process active",
        )


class MockFailingVerifier(LocationLaunchVerifier):
    """Mock verifier returning failed verification."""

    async def verify_location_opened(
        self, record: LocationRecord, pid: int | None, launch_timestamp: float, timeout_seconds: float | None = None
    ) -> VerificationResult:
        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=False,
            evidence=f"Mock failure to verify '{record.display_name}'.",
            expected=f"Explorer at '{record.display_name}'",
            actual="Process not detected",
            error="Explorer process not found",
        )


@pytest.mark.asyncio
async def test_launcher_successful_open_mocked():
    """LocationLauncher successfully coordinates resolution, launch, and verification."""
    adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True)
    verifier = MockAlwaysVerifiedVerifier()
    launcher = LocationLauncher(adapter=adapter, verifier=verifier)

    res = await launcher.open_location(target="Downloads")
    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["target"] == "Downloads"
    assert res.data["target_type"] == TargetType.KNOWN_FOLDER.value
    assert res.verification_status == "VERIFIED"


@pytest.mark.asyncio
async def test_launcher_dry_run():
    """LocationLauncher dry run simulates execution without invoking adapter."""
    adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True)
    launcher = LocationLauncher(adapter=adapter)

    res = await launcher.open_location(target="This PC", dry_run=True)
    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["target_type"] == TargetType.THIS_PC.value
    assert res.data["pid"] == 9999


@pytest.mark.asyncio
async def test_launcher_adapter_failure():
    """Adapter failure raises FileExplorerOpenFailedError."""
    adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True)
    adapter.should_fail_general = True
    launcher = LocationLauncher(adapter=adapter)

    with pytest.raises(FileExplorerOpenFailedError) as exc_info:
        await launcher.open_location(target="Downloads")
    assert "failed" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_launcher_verification_failure():
    """Failed verification raises LocationVerificationFailedError."""
    adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True)
    verifier = MockFailingVerifier()
    launcher = LocationLauncher(adapter=adapter, verifier=verifier, max_retries=0)

    with pytest.raises(LocationVerificationFailedError) as exc_info:
        await launcher.open_location(target="Downloads")
    assert "verification failed" in str(exc_info.value).lower()


# ==========================================
# 5. Tool Registry & OpenSystemLocationTool Tests
# ==========================================


@pytest.mark.asyncio
async def test_open_system_location_tool_execution():
    """OpenSystemLocationTool executes correctly and produces standard dictionary output."""
    adapter = FakeSystemAdapter(platform_name="windows", is_available_flag=True)
    verifier = MockAlwaysVerifiedVerifier()
    launcher = LocationLauncher(adapter=adapter, verifier=verifier)
    tool = OpenSystemLocationTool(launcher=launcher)

    ctx = ExecutionContext(task_id="task-loc-1", step_id="step-1")
    result = await tool.execute(ctx, {"target": "Downloads"})

    assert result["started"] is True
    assert result["target"] == "Downloads"
    assert "resolved_path" in result
    assert result["location"] == "Downloads"


@pytest.mark.asyncio
async def test_open_system_location_tool_invalid_argument():
    """ToolArgumentInvalidError is raised for empty arguments or non-existent paths."""
    tool = OpenSystemLocationTool()
    ctx = ExecutionContext(task_id="task-loc-2", step_id="step-1")

    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"target": ""})

    with pytest.raises(ToolArgumentInvalidError):
        await tool.execute(ctx, {"target": "C:\\NonExistent_Fake_Dir_9999"})


def test_tool_registry_includes_location_tools():
    """Default ToolRegistry includes OpenSystemLocationTool and aliases."""
    reg = get_default_tool_registry()

    assert reg.has("system.open_system_location") is True
    assert reg.has("system.open_file_explorer") is True
    assert reg.has("system.open_location") is True

    tool = reg.get("system.open_system_location")
    assert isinstance(tool, OpenSystemLocationTool)
    assert tool.risk_level == RiskLevel.LOW
    assert tool.side_effect == SideEffectType.NO_SIDE_EFFECT
