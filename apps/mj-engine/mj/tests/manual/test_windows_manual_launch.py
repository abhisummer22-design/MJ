"""Real Windows manual tests for Phase 2.3 Controlled Application Launch."""

import sys

import pytest

from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.applications.errors import (
    ApplicationNotFoundError,
    ApplicationTargetInvalidError,
)
from mj.tools.system.applications.launcher import ApplicationLauncher


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_discovery():
    """Discover real applications installed on the Windows host."""
    service = ApplicationDiscoveryService()
    catalog = service.discover_applications(force_refresh=True)

    assert len(catalog) > 0
    app_names = [a.display_name.lower() for a in catalog]
    assert "notepad" in app_names or "calculator" in app_names or "file explorer" in app_names


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_notepad_launch():
    """Launch real Notepad application on Windows and verify process observation."""
    import os
    import signal

    launcher = ApplicationLauncher()
    res = await launcher.launch(query="Notepad")

    try:
        assert res.success is True
        assert res.status == "COMPLETED"
        assert res.data["display_name"] == "Notepad"
        assert res.data["pid"] is not None
        assert res.verification_status == "VERIFIED"
    finally:
        pid = res.data.get("pid")
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:  # noqa: BLE001, S110
                pass


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_not_found():
    """Querying non-existent application on real Windows raises ApplicationNotFoundError."""
    launcher = ApplicationLauncher()
    with pytest.raises(ApplicationNotFoundError) as exc_info:
        await launcher.launch(query="XYZ Random NonExistent App 9999")
    assert "not found" in str(exc_info.value).lower()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host required for manual integration tests")
@pytest.mark.asyncio
async def test_manual_real_windows_injection_protection():
    """Attempting command injection characters is caught and rejected."""
    launcher = ApplicationLauncher()
    with pytest.raises((ApplicationTargetInvalidError, ApplicationNotFoundError)):
        await launcher.launch(query="notepad; whoami")
