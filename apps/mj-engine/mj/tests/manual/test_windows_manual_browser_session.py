"""Real Windows manual tests for Phase 2.16 Browser Session Manager."""

import importlib.util

import pytest

from mj.tools.web.browser.models import BrowserSessionState
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser.verifier import BrowserSessionVerifier

PLAYWRIGHT_INSTALLED = importlib.util.find_spec("playwright") is not None


@pytest.mark.skipif(not PLAYWRIGHT_INSTALLED, reason="Playwright package required for live browser tests")
@pytest.mark.asyncio
async def test_windows_manual_browser_session_lifecycle():
    """Live Windows manual test: Start real Playwright Chromium session, inspect health, switch tabs, close cleanly."""
    provider = PlaywrightBrowserProvider(headless=True)
    manager = BrowserSessionManager(provider=provider)
    verifier = BrowserSessionVerifier()
    session_id = "win_manual_session"

    try:
        # 1. Start browser
        snapshot = await manager.start_session(
            session_id=session_id,
            browser_type="chromium",
            headless=True,
            timeout_seconds=30.0,
        )
        assert snapshot.state == BrowserSessionState.READY
        assert snapshot.tabs_count == 1
        assert snapshot.active_tab_id is not None

        # 2. Verify snapshot
        v_ok, _ = verifier.verify_session(snapshot)
        assert v_ok is True

        # 3. Check health
        health = await manager.get_health(session_id=session_id)
        assert health.is_connected is True
        assert health.has_context is True
        assert health.has_active_page is True
        assert health.status == "HEALTHY"

        # 4. Open and switch tabs
        tab2 = await manager.new_tab(session_id=session_id, set_active=True)
        assert tab2.tab_id is not None
        assert tab2.is_active is True

        tabs = await manager.list_tabs(session_id=session_id)
        assert len(tabs) == 2

        # Switch back to first tab
        tab1_id = next(t.tab_id for t in tabs if t.tab_id != tab2.tab_id)
        switched = await manager.switch_tab(tab_id=tab1_id, session_id=session_id)
        assert switched.active_tab_id == tab1_id

        # 5. Session reuse test: get_or_start returns the same healthy session
        reused = await manager.get_or_start_session(session_id=session_id)
        assert reused.session_id == session_id
        assert reused.state == BrowserSessionState.READY
        assert reused.tabs_count == 2

        # 6. Close tab2
        after_close_tab = await manager.close_tab(tab_id=tab2.tab_id, session_id=session_id)
        assert after_close_tab.tabs_count == 1

    finally:
        # 7. Close session cleanly
        closed = await manager.close_session(session_id=session_id)
        assert closed is True

        health_closed = await manager.get_health(session_id=session_id)
        assert health_closed.status in ("CLOSED", "FAILED")
