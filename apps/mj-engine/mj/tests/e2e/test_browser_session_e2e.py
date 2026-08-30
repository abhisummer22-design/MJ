"""End-to-End production integration tests for Phase 2.16 Browser Session Manager with real Playwright."""

import pytest

from mj.tools.web.browser.models import BrowserSessionState
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser.verifier import BrowserSessionVerifier


@pytest.mark.asyncio
async def test_real_playwright_browser_session_e2e():
    """Production E2E: Real Playwright -> Real Browser Process -> Real Session State -> Real Verification -> Real Clean Shutdown."""
    provider = PlaywrightBrowserProvider(default_headless=True)
    manager = BrowserSessionManager(provider=provider)
    verifier = BrowserSessionVerifier()
    session_id = "e2e_real_browser_test"

    try:
        # 1. Start real Playwright browser session
        snapshot = await manager.start_session(
            session_id=session_id,
            browser_type="chromium",
            headless=True,
            timeout_seconds=30.0,
        )
        assert snapshot.session_id == session_id
        assert snapshot.state == BrowserSessionState.READY
        assert snapshot.tabs_count == 1
        assert snapshot.active_tab_id is not None
        assert snapshot.current_url == "about:blank"

        # 2. Verify session via verifier
        verified, evidence = verifier.verify_session(snapshot)
        assert verified is True
        assert "READY" in evidence

        # 3. Verify health
        health = await manager.get_health(session_id=session_id)
        assert health.is_connected is True
        assert health.has_context is True
        assert health.has_active_page is True
        assert health.status == "HEALTHY"

        verified_health, _ = verifier.verify_health(health)
        assert verified_health is True

        # 4. Open second tab
        new_tab = await manager.new_tab(session_id=session_id, url=None, set_active=True)
        assert new_tab.tab_id is not None

        # 5. List tabs
        tabs = await manager.list_tabs(session_id=session_id)
        assert len(tabs) == 2

        # 6. Close second tab
        snap_after_close = await manager.close_tab(tab_id=new_tab.tab_id, session_id=session_id)
        assert snap_after_close.tabs_count == 1

        # 7. Access current page
        page = await manager.get_current_page(session_id=session_id)
        assert page is not None
        assert not page.is_closed()

    finally:
        # 8. Clean graceful shutdown
        closed = await manager.close_session(session_id=session_id)
        assert closed is True

        health_post_close = await manager.get_health(session_id=session_id)
        assert health_post_close.status in ("CLOSED", "FAILED")
