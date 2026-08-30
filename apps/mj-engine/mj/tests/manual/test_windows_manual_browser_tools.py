"""Windows manual test for Phase 2.17 Browser Tools on real Chromium / Edge engines."""

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser_tool import (
    BrowserClickTool,
    BrowserOpenTool,
    BrowserScrollTool,
    BrowserTypeTool,
)


@pytest.mark.asyncio
async def test_windows_manual_browser_tools_interactive():
    """Manual test for Windows browser automation actions."""
    provider = PlaywrightBrowserProvider(default_headless=True)
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)

    sess_id = "manual_win_browser_sess"
    ctx = ExecutionContext(request_id="man_req_1", session_id=sess_id)

    open_tool = BrowserOpenTool(service=service)
    scroll_tool = BrowserScrollTool(service=service)
    click_tool = BrowserClickTool(service=service)
    type_tool = BrowserTypeTool(service=service)

    try:
        # Open
        r_open = await open_tool.execute(ctx, {"session_id": sess_id})
        assert r_open["status"] == "COMPLETED"

        # Populate page
        page = await session_manager.get_current_page(session_id=sess_id)
        await page.set_content("<div style='height: 3000px;'><input id='inp'/><button id='btn'>Go</button></div>")

        # Type & Click
        r_type = await type_tool.execute(ctx, {"selector": "#inp", "value": "Windows test", "session_id": sess_id})
        assert r_type["status"] == "COMPLETED"

        r_click = await click_tool.execute(ctx, {"selector": "#btn", "session_id": sess_id})
        assert r_click["status"] == "COMPLETED"

        # Scroll
        r_scroll = await scroll_tool.execute(ctx, {"direction": "down", "pixels": 400, "session_id": sess_id})
        assert r_scroll["status"] == "COMPLETED"
        assert r_scroll["verified"] is True

    finally:
        await session_manager.close_all()
