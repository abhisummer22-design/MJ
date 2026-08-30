"""Real Windows manual tests for Phase 2.4 File Explorer / My Computer Control."""

import os
import sys

import pytest

from mj.domain.enums import VerificationStatus
from mj.tools.system.locations.errors import (
    DriveNotFoundError,
    InvalidLocationError,
)
from mj.tools.system.locations.launcher import LocationLauncher
from mj.tools.system.locations.models import TargetType


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_file_explorer_open():
    """Manual Test 1: 'File Explorer kholo' opens File Explorer."""
    launcher = LocationLauncher()
    res = await launcher.open_location(target="File Explorer kholo")

    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["target_type"] == TargetType.FILE_EXPLORER.value
    assert res.verification_status == VerificationStatus.VERIFIED.value


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_this_pc_open():
    """Manual Tests 2 & 3: 'My Computer kholo' / 'This PC open karo' opens This PC."""
    launcher = LocationLauncher()
    res = await launcher.open_location(target="This PC open karo")

    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["target_type"] == TargetType.THIS_PC.value
    assert "shell:::" in res.data["resolved_path"]
    assert res.verification_status == VerificationStatus.VERIFIED.value


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_c_drive_open():
    """Manual Test 4: 'C drive kholo' opens C:\\ drive."""
    launcher = LocationLauncher()
    res = await launcher.open_location(target="C drive kholo")

    assert res.success is True
    assert res.status == "COMPLETED"
    assert res.data["target_type"] == TargetType.DRIVE.value
    assert res.data["resolved_path"] == "C:\\"
    assert res.verification_status == VerificationStatus.VERIFIED.value


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_d_drive_or_handled():
    """Manual Test 5: 'D drive kholo' opens D:\\ if present or handles DRIVE_NOT_FOUND."""
    launcher = LocationLauncher()
    if os.path.exists("D:\\"):
        res = await launcher.open_location(target="D drive kholo")
        assert res.success is True
        assert res.data["resolved_path"] == "D:\\"
    else:
        with pytest.raises(DriveNotFoundError):
            await launcher.open_location(target="D drive kholo")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_known_folders_open():
    """Manual Tests 6, 7, 8: 'Downloads kholo', 'Documents kholo', 'Desktop kholo'."""
    launcher = LocationLauncher()
    for folder in ["Downloads kholo", "Documents kholo", "Desktop kholo"]:
        res = await launcher.open_location(target=folder)
        assert res.success is True
        assert res.status == "COMPLETED"
        assert res.data["target_type"] == TargetType.KNOWN_FOLDER.value
        assert os.path.exists(res.data["resolved_path"])
        assert res.verification_status == VerificationStatus.VERIFIED.value


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_invalid_drive():
    """Manual Test 9: 'Z drive kholo' when Z: does not exist raises DriveNotFoundError."""
    launcher = LocationLauncher()
    if not os.path.exists("Z:\\"):
        with pytest.raises(DriveNotFoundError) as exc_info:
            await launcher.open_location(target="Z drive kholo")
        assert "Z:" in str(exc_info.value)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_malicious_input():
    """Manual Test 10: Malicious input 'C:\\test && whoami' is rejected safely."""
    launcher = LocationLauncher()
    with pytest.raises(InvalidLocationError) as exc_info:
        await launcher.open_location(target="C:\\test && whoami")
    assert "forbidden" in str(exc_info.value).lower()
