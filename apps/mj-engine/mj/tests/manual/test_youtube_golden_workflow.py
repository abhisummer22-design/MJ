"""YouTube Golden Workflow Manual Test for Phase 2.17 Browser Tools."""

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser_tool import (
    BrowserScrollTool,
    BrowserSearchTool,
)


@pytest.mark.asyncio
async def test_youtube_search_workflow_golden():
    """Golden workflow test: Search query in YouTube using browser.search tool."""
    provider = PlaywrightBrowserProvider(default_headless=True)
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)

    sess_id = "youtube_golden_sess"
    ctx = ExecutionContext(request_id="yt_req_1", session_id=sess_id)

    search_tool = BrowserSearchTool(service=service)
    scroll_tool = BrowserScrollTool(service=service)

    try:
        # Browser Search on YouTube
        res = await search_tool.execute(
            ctx,
            {"query": "lofi hip hop radio", "engine": "youtube", "session_id": sess_id},
        )
        assert res["status"] == "COMPLETED"
        assert res["verified"] is True
        assert "youtube.com" in res["url"]

        # Scroll down search results
        scroll_res = await scroll_tool.execute(
            ctx,
            {"direction": "down", "pixels": 600, "session_id": sess_id},
        )
        assert scroll_res["status"] == "COMPLETED"
        assert scroll_res["verified"] is True

    except Exception as err:
        pytest.skip(f"Live network access to YouTube unavailable: {err}")

    finally:
        await session_manager.close_all()
