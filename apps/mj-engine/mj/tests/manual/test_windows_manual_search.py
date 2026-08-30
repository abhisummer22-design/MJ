"""Real Windows manual and integration tests for Phase 2.6 File & Folder Search."""

import asyncio
import sys
from pathlib import Path

import pytest

from mj.tools.system.search import FileSearchService


@pytest.mark.skipif(sys.platform != "win32", reason="Requires real Windows host environment")
class TestWindowsManualSearch:
    """Manual test suite running against real Windows filesystem locations."""

    @classmethod
    def setup_class(cls):
        """Set up controlled test data under Downloads and Desktop without altering user data."""
        downloads_dir = Path.home() / "Downloads" / "MJ_Search_Test"
        downloads_dir.mkdir(parents=True, exist_ok=True)

        (downloads_dir / "report.pdf").write_text("Test PDF content", encoding="utf-8")
        (downloads_dir / "report-final.pdf").write_text("Final test report", encoding="utf-8")
        (downloads_dir / "notes.txt").write_text("Meeting notes", encoding="utf-8")
        (downloads_dir / "data.xlsx").write_text("Excel binary test mock", encoding="utf-8")

        desktop_dir = Path.home() / "Desktop" / "MJ_Search_Desktop"
        desktop_dir.mkdir(parents=True, exist_ok=True)
        (desktop_dir / "aiqa_notes.txt").write_text("AIQA notes", encoding="utf-8")

        cls.downloads_test_dir = downloads_dir
        cls.desktop_test_dir = desktop_dir

    @classmethod
    def teardown_class(cls):
        """Clean up controlled test directories."""
        try:
            import shutil
            if cls.downloads_test_dir.exists():
                shutil.rmtree(cls.downloads_test_dir, ignore_errors=True)
            if cls.desktop_test_dir.exists():
                shutil.rmtree(cls.desktop_test_dir, ignore_errors=True)
        except Exception:  # noqa: BLE001, S110
            pass

    @pytest.mark.asyncio
    async def test_manual_1_exact_search(self):
        """Test 1: Exact search 'Downloads mein report.pdf dhundho'."""
        service = FileSearchService()
        payload = await service.search(
            query="report.pdf",
            scope=str(self.downloads_test_dir),
            file_type="file",
        )
        assert payload.total_matches >= 1
        assert payload.results[0].name == "report.pdf"
        assert payload.results[0].confidence == 1.0
        assert payload.results[0].verified is True

    @pytest.mark.asyncio
    async def test_manual_2_partial_search(self):
        """Test 2: Partial search 'Downloads mein report dhundho'."""
        service = FileSearchService()
        payload = await service.search(
            query="report",
            scope=str(self.downloads_test_dir),
            file_type="file",
        )
        names = [r.name for r in payload.results]
        assert "report.pdf" in names
        assert "report-final.pdf" in names

    @pytest.mark.asyncio
    async def test_manual_3_extension_search(self):
        """Test 3: Extension filter 'Downloads mein PDF files dhundho'."""
        service = FileSearchService()
        payload = await service.search(
            query="*",
            scope=str(self.downloads_test_dir),
            extension=".pdf",
            file_type="file",
        )
        assert payload.total_matches >= 2
        for item in payload.results:
            assert item.extension == ".pdf"

    @pytest.mark.asyncio
    async def test_manual_4_folder_search(self):
        """Test 4: Folder search 'Desktop par MJ_Search_Desktop folder dhundho'."""
        service = FileSearchService()
        payload = await service.search(
            query="MJ_Search_Desktop",
            scope="Desktop",
            file_type="folder",
        )
        assert payload.total_matches >= 1
        folder_names = [r.name for r in payload.results]
        assert "MJ_Search_Desktop" in folder_names

    @pytest.mark.asyncio
    async def test_manual_5_scope_isolation(self):
        """Test 5: Scope isolation - searching Documents for test data in Downloads."""
        service = FileSearchService()
        payload = await service.search(
            query="MJ_Search_Test_NonExistent_XYZ",
            scope="Documents",
            file_type="both",
        )
        assert payload.total_matches == 0
        assert payload.results == []

    @pytest.mark.asyncio
    async def test_manual_6_no_match(self):
        """Test 6: No match query returns success=true and empty list."""
        service = FileSearchService()
        payload = await service.search(
            query="xyz_file_that_does_not_exist_999",
            scope="Downloads",
            file_type="both",
        )
        assert payload.total_matches == 0
        assert payload.results == []

    @pytest.mark.asyncio
    async def test_manual_7_result_limit(self):
        """Test 7: Result limit enforcement and truncation flag."""
        service = FileSearchService()
        payload = await service.search(
            query="*",
            scope=str(self.downloads_test_dir),
            limit=2,
        )
        assert payload.returned_matches == 2
        assert payload.truncated is True

    @pytest.mark.asyncio
    async def test_manual_8_cancellation(self):
        """Test 8: Task cancellation cleanly halts search."""
        service = FileSearchService()

        async def run_search():
            return await service.search(
                query="*",
                scope="Downloads",
                limit=100,
            )

        task = asyncio.create_task(run_search())
        await asyncio.sleep(0.001)
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task
