"""Manual Real Windows Live Test for Controlled File Operations (Phase 2.12)."""

import os
from pathlib import Path
import sys
import pytest

from mj.tools.system.adapters.windows import WindowsAdapter
from mj.tools.system.file_operations import FileOperationsTool
from mj.tools.system.files.service import FileOperationService


@pytest.mark.skipif(sys.platform != "win32", reason="Windows live file operations test only runs on Windows OS")
@pytest.mark.asyncio
async def test_windows_live_filesystem_operations_lifecycle():
    """Live verification of rename, copy, move, and delete on Windows filesystem in %TEMP%."""
    temp_dir = Path(os.environ.get("TEMP", "C:/Temp")) / "MJ_FileOps_Test"
    temp_dir.mkdir(parents=True, exist_ok=True)

    adapter = WindowsAdapter()
    service = FileOperationService()

    try:
        # 1. Setup Source File
        src_file = temp_dir / "live_report.txt"
        src_file.write_text("Windows Live File Ops Test Data", encoding="utf-8")
        assert src_file.exists()

        # 2. Live Rename
        renamed_file = temp_dir / "live_report_v2.txt"
        r_res = await adapter.file_operations(
            operation="rename",
            source=str(src_file),
            destination=str(renamed_file),
        )
        assert r_res.success is True
        assert not src_file.exists()
        assert renamed_file.exists()

        # 3. Live Copy
        sub_dir = temp_dir / "SubFolder"
        sub_dir.mkdir(exist_ok=True)
        c_res = await adapter.file_operations(
            operation="copy",
            source=str(renamed_file),
            destination=str(sub_dir),
        )
        assert c_res.success is True
        copied_file = sub_dir / "live_report_v2.txt"
        assert renamed_file.exists()
        assert copied_file.exists()

        # 4. Live Move
        moved_target = temp_dir / "final_archive.txt"
        m_res = await adapter.file_operations(
            operation="move",
            source=str(copied_file),
            destination=str(moved_target),
        )
        assert m_res.success is True
        assert not copied_file.exists()
        assert moved_target.exists()

        # 5. Live Delete
        d_res1 = await adapter.file_operations(
            operation="delete",
            source=str(renamed_file),
        )
        assert d_res1.success is True
        assert not renamed_file.exists()

        d_res2 = await adapter.file_operations(
            operation="delete",
            source=str(moved_target),
        )
        assert d_res2.success is True
        assert not moved_target.exists()

        # Delete empty sub_dir
        d_res3 = await adapter.file_operations(
            operation="delete",
            source=str(sub_dir),
        )
        assert d_res3.success is True
        assert not sub_dir.exists()

    finally:
        # Cleanup
        if temp_dir.exists():
            import shutil

            shutil.rmtree(str(temp_dir), ignore_errors=True)
