"""Production End-to-End test for Phase 2.17 Browser Tools using real Chromium engine."""

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser_tool import (
    BrowserClickTool,
    BrowserCloseTabTool,
    BrowserOpenTool,
    BrowserScrollTool,
    BrowserTypeTool,
)


@pytest.mark.asyncio
async def test_production_browser_tools_e2e_real_engine():
    """Real Playwright Chromium End-to-End Workflow with verified action executions."""
    provider = PlaywrightBrowserProvider(default_headless=True)
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)

    sess_id = "e2e_real_browser_test"
    ctx = ExecutionContext(request_id="e2e_req_1", session_id=sess_id)

    open_tool = BrowserOpenTool(service=service)
    scroll_tool = BrowserScrollTool(service=service)
    click_tool = BrowserClickTool(service=service)
    type_tool = BrowserTypeTool(service=service)
    close_tab_tool = BrowserCloseTabTool(service=service)

    try:
        # Step 1: Open browser session
        r_open = await open_tool.execute(ctx, {"session_id": sess_id})
        assert r_open["status"] == "COMPLETED"
        assert r_open["verified"] is True

        # Step 2: Populate real DOM content on active page for deterministic interaction
        page = await session_manager.get_current_page(session_id=sess_id)
        await page.set_content(
            """
            <html>
                <head><title>E2E Test Page</title></head>
                <body style="height: 2000px; padding: 20px;">
                    <h1>Browser Tools Real E2E</h1>
                    <input id="test-input" placeholder="Enter query" type="text" />
                    <button id="test-button">Search Button</button>
                    <div id="result">Initial State</div>
                    <script>
                        document.getElementById('test-button').onclick = function() {
                            document.getElementById('result').innerText = 'Clicked Successfully';
                        };
                    </script>
                </body>
            </html>
            """
        )

        # Step 3: Type text into real input field
        r_type = await type_tool.execute(ctx, {"selector": "#test-input", "value": "Agentic AI", "session_id": sess_id})
        assert r_type["status"] == "COMPLETED"
        assert r_type["verified"] is True

        # Step 4: Click button on real page
        r_click = await click_tool.execute(ctx, {"selector": "#test-button", "session_id": sess_id})
        assert r_click["status"] == "COMPLETED"
        assert r_click["verified"] is True

        # Step 5: Scroll page down
        r_scroll = await scroll_tool.execute(ctx, {"direction": "down", "pixels": 500, "session_id": sess_id})
        assert r_scroll["status"] == "COMPLETED"
        assert r_scroll["verified"] is True

        # Step 6: Close tab
        r_close_tab = await close_tab_tool.execute(ctx, {"session_id": sess_id})
        assert r_close_tab["status"] == "COMPLETED"

    finally:
        await session_manager.close_all()
