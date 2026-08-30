"""Real Windows Live Filesystem Manual & Automated Test Suite for Overwrite Safety Hardening.

Executes physical filesystem operations in %TEMP%\\MJ_FileOps_Overwrite_Test\\ to verify:
1. Real Windows Copy Overwrite (content verification)
2. Real Windows Rename Overwrite (source deleted, dest updated)
3. Real Windows Move Overwrite (source deleted, dest updated)
4. Unauthorized attempts strictly preserve existing destination content.
"""

import tempfile
from pathlib import Path

import pytest

from mj.tools.system.files.errors import DestinationAlreadyExistsError
from mj.tools.system.files.models import FileOperationType
from mj.tools.system.files.service import FileOperationService


@pytest.fixture
def real_windows_overwrite_sandbox():
    """Create dedicated test folder in real Windows %TEMP%."""
    temp_dir = Path(tempfile.gettempdir()) / "MJ_FileOps_Overwrite_Test"
    temp_dir.mkdir(parents=True, exist_ok=True)
    yield temp_dir
    # Cleanup after test
    import shutil

    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.mark.asyncio
async def test_real_windows_copy_overwrite(real_windows_overwrite_sandbox: Path):
    """Test copy overwrite on real Windows filesystem verifying distinct content transformation."""
    src = real_windows_overwrite_sandbox / "source.txt"
    dst = real_windows_overwrite_sandbox / "destination.txt"

    src.write_text("NEW_SOURCE_PAYLOAD_V2", encoding="utf-8")
    dst.write_text("OLD_DESTINATION_PAYLOAD_V1", encoding="utf-8")

    service = FileOperationService()

    # 1. Without Overwrite Authorization -> Rejected
    with pytest.raises(DestinationAlreadyExistsError):
        await service.execute_action(
            operation=FileOperationType.COPY,
            source=str(src),
            destination=str(dst),
            overwrite_authorized=False,
            force=False,
        )

    # Verify destination was not touched
    assert dst.read_text(encoding="utf-8") == "OLD_DESTINATION_PAYLOAD_V1"
    assert src.read_text(encoding="utf-8") == "NEW_SOURCE_PAYLOAD_V2"

    # 2. With Overwrite Authorization -> Succeeded & Verified
    res = await service.execute_action(
        operation=FileOperationType.COPY,
        source=str(src),
        destination=str(dst),
        overwrite_authorized=True,
        force=False,
    )

    assert res.status == "COMPLETED"
    assert res.verified is True
    assert res.overwritten is True
    assert dst.read_text(encoding="utf-8") == "NEW_SOURCE_PAYLOAD_V2"
    assert src.read_text(encoding="utf-8") == "NEW_SOURCE_PAYLOAD_V2"


@pytest.mark.asyncio
async def test_real_windows_rename_overwrite(real_windows_overwrite_sandbox: Path):
    """Test rename overwrite on real Windows filesystem verifying atomic replacement and source removal."""
    src = real_windows_overwrite_sandbox / "rename_source.txt"
    dst = real_windows_overwrite_sandbox / "rename_destination.txt"

    src.write_text("RENAME_SOURCE_PAYLOAD_V2", encoding="utf-8")
    dst.write_text("RENAME_OLD_DEST_PAYLOAD_V1", encoding="utf-8")

    service = FileOperationService()

    # 1. Unauthorized attempt
    with pytest.raises(DestinationAlreadyExistsError):
        await service.execute_action(
            operation=FileOperationType.RENAME,
            source=str(src),
            destination=str(dst),
            overwrite_authorized=False,
        )

    assert dst.read_text(encoding="utf-8") == "RENAME_OLD_DEST_PAYLOAD_V1"
    assert src.exists()

    # 2. Authorized attempt
    res = await service.execute_action(
        operation=FileOperationType.RENAME,
        source=str(src),
        destination=str(dst),
        overwrite_authorized=True,
    )

    assert res.status == "COMPLETED"
    assert res.verified is True
    assert res.overwritten is True
    assert not src.exists()
    assert dst.read_text(encoding="utf-8") == "RENAME_SOURCE_PAYLOAD_V2"


@pytest.mark.asyncio
async def test_real_windows_move_overwrite(real_windows_overwrite_sandbox: Path):
    """Test move overwrite into subdirectory on real Windows filesystem."""
    sub = real_windows_overwrite_sandbox / "target_folder"
    sub.mkdir(parents=True, exist_ok=True)

    src = real_windows_overwrite_sandbox / "move_source.txt"
    dst = sub / "move_destination.txt"

    src.write_text("MOVE_SOURCE_CONTENT_V2", encoding="utf-8")
    dst.write_text("MOVE_OLD_DEST_CONTENT_V1", encoding="utf-8")

    service = FileOperationService()

    # 1. Unauthorized attempt
    with pytest.raises(DestinationAlreadyExistsError):
        await service.execute_action(
            operation=FileOperationType.MOVE,
            source=str(src),
            destination=str(dst),
            overwrite_authorized=False,
        )

    assert dst.read_text(encoding="utf-8") == "MOVE_OLD_DEST_CONTENT_V1"
    assert src.exists()

    # 2. Authorized attempt
    res = await service.execute_action(
        operation=FileOperationType.MOVE,
        source=str(src),
        destination=str(dst),
        overwrite_authorized=True,
    )

    assert res.status == "COMPLETED"
    assert res.verified is True
    assert res.overwritten is True
    assert not src.exists()
    assert dst.read_text(encoding="utf-8") == "MOVE_SOURCE_CONTENT_V2"
