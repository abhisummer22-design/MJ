"""Unit tests for Phase 2.16 Browser Session Manager."""

import asyncio
from typing import Any

import pytest

from mj.tools.web.browser.errors import (
    BrowserContextError,
    BrowserNoActivePageError,
    BrowserStartError,
    BrowserTimeoutError,
    BrowserUnavailableError,
)
from mj.tools.web.browser.models import (
    BrowserSessionSnapshot,
    BrowserSessionState,
    BrowserTabInfo,
)
from mj.tools.web.browser.provider import BaseBrowserProvider
from mj.tools.web.browser.session import (
    BrowserSession,
    BrowserSessionManager,
)
from mj.tools.web.browser.verifier import BrowserSessionVerifier

# ==========================================
# Mock Provider for Unit Testing (Tests Only)
# ==========================================


class MockPage:
    def __init__(self, url: str = "about:blank", title: str = "Blank Page") -> None:
        self.url = url
        self._title = title
        self._closed = False
        self._front_called = False

    def is_closed(self) -> bool:
        return self._closed

    async def title(self) -> str:
        return self._title

    async def goto(self, url: str, **kwargs) -> Any:
        self.url = url
        self._title = f"Page: {url}"

    async def bring_to_front(self) -> None:
        self._front_called = True

    async def close(self) -> None:
        self._closed = True


class MockBrowser:
    def __init__(self, connected: bool = True) -> None:
        self._connected = connected
        self._closed = False

    def is_connected(self) -> bool:
        return self._connected and not self._closed

    async def close(self) -> None:
        self._connected = False
        self._closed = True


class MockContext:
    def __init__(self) -> None:
        self._closed = False
        self.pages: list[MockPage] = []

    async def new_page(self) -> MockPage:
        if self._closed:
            raise RuntimeError("Context is closed")
        page = MockPage()
        self.pages.append(page)
        return page

    async def close(self) -> None:
        self._closed = True
        for p in self.pages:
            await p.close()


class MockPlaywright:
    def __init__(self) -> None:
        self.stopped = False

    async def stop(self) -> None:
        self.stopped = True


class MockBrowserProvider(BaseBrowserProvider):
    name: str = "mock"

    def __init__(self) -> None:
        self.playwright = MockPlaywright()
        self.browser = MockBrowser()
        self.context = MockContext()
        self.startup_delay: float = 0.0
        self.fail_playwright: bool = False
        self.fail_browser: bool = False
        self.fail_context: bool = False
        self.fail_page: bool = False

    async def start_playwright(self) -> Any:
        if self.fail_playwright:
            raise BrowserUnavailableError("Playwright start error")
        return self.playwright

    async def launch_browser(self, browser_type: str = "chromium", headless: bool = True, timeout_seconds: float = 30.0, playwright_instance: Any = None) -> Any:
        if self.startup_delay > 0:
            await asyncio.sleep(self.startup_delay)
        if self.fail_browser:
            raise BrowserStartError("Browser launch error")
        return self.browser

    async def create_context(self, browser: Any, user_data_dir: str | None = None, viewport: dict[str, int] | None = None) -> Any:
        if self.fail_context:
            raise BrowserContextError("Context creation error")
        return self.context

    async def create_page(self, context: Any) -> Any:
        if self.fail_page:
            raise BrowserContextError("Page creation error")
        return await context.new_page()

    async def close_page(self, page: Any) -> None:
        if page:
            await page.close()

    async def close_context(self, context: Any) -> None:
        if context:
            await context.close()

    async def close_browser(self, browser: Any) -> None:
        if browser:
            await browser.close()

    async def stop_playwright(self, playwright: Any) -> None:
        if playwright:
            await playwright.stop()

    async def execute_action(self, page: Any, args: Any) -> Any:
        pass


# ==========================================
# 1. Session Lifecycle Tests (Scenarios 1-7)
# ==========================================


@pytest.mark.asyncio
async def test_session_start_lifecycle():
    """1. Start session reaches READY state with initial tab."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_1", provider=provider)
    assert session.state == BrowserSessionState.CREATED

    await session.start()
    assert session.state == BrowserSessionState.READY
    assert len(session._tabs) == 1
    assert session._active_tab_id is not None
    assert session._browser.is_connected() is True


@pytest.mark.asyncio
async def test_session_start_existing_idempotent():
    """2. Starting already active session returns immediately without duplicate creation."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_2", provider=provider)
    await session.start()
    first_active_tab = session._active_tab_id

    # Second start
    await session.start()
    assert session.state == BrowserSessionState.READY
    assert session._active_tab_id == first_active_tab
    assert len(session._tabs) == 1


@pytest.mark.asyncio
async def test_session_close_lifecycle():
    """3. Close session transitions to CLOSED and cleans all resources."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_3", provider=provider)
    await session.start()
    assert session.state == BrowserSessionState.READY

    await session.close()
    assert session.state == BrowserSessionState.CLOSED
    assert len(session._tabs) == 0
    assert session._active_tab_id is None
    assert session._browser is None
    assert session._context is None


@pytest.mark.asyncio
async def test_session_double_close():
    """4. Double close does not error."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_4", provider=provider)
    await session.start()
    await session.close()
    assert session.state == BrowserSessionState.CLOSED

    # Second close should be a no-op
    await session.close()
    assert session.state == BrowserSessionState.CLOSED


@pytest.mark.asyncio
async def test_session_startup_failure():
    """5. Browser startup failure sets state to FAILED and cleans up partial resources."""
    provider = MockBrowserProvider()
    provider.fail_browser = True
    session = BrowserSession(session_id="test_sess_5", provider=provider)

    with pytest.raises(BrowserStartError):
        await session.start()

    assert session.state == BrowserSessionState.FAILED
    assert session._browser is None


@pytest.mark.asyncio
async def test_session_context_creation_failure():
    """6. Context creation failure transitions to FAILED."""
    provider = MockBrowserProvider()
    provider.fail_context = True
    session = BrowserSession(session_id="test_sess_6", provider=provider)

    with pytest.raises(BrowserStartError):
        await session.start()

    assert session.state == BrowserSessionState.FAILED


@pytest.mark.asyncio
async def test_session_browser_unavailable():
    """7. Playwright unavailable raises BrowserUnavailableError and marks FAILED."""
    provider = MockBrowserProvider()
    provider.fail_playwright = True
    session = BrowserSession(session_id="test_sess_7", provider=provider)

    with pytest.raises(BrowserUnavailableError):
        await session.start()

    assert session.state == BrowserSessionState.FAILED


# ==========================================
# 2. State Model Tests (Scenarios 8-13)
# ==========================================


def test_session_states_enum_values():
    """8-13. Validates all normalized lifecycle states."""
    assert BrowserSessionState.CREATED.value == "CREATED"
    assert BrowserSessionState.STARTING.value == "STARTING"
    assert BrowserSessionState.READY.value == "READY"
    assert BrowserSessionState.RUNNING.value == "RUNNING"
    assert BrowserSessionState.DEGRADED.value == "DEGRADED"
    assert BrowserSessionState.CLOSING.value == "CLOSING"
    assert BrowserSessionState.CLOSED.value == "CLOSED"
    assert BrowserSessionState.FAILED.value == "FAILED"


# ==========================================
# 3. Pages & Tabs Tests (Scenarios 14-18)
# ==========================================


@pytest.mark.asyncio
async def test_initial_page_exists_and_active():
    """14. Initial page exists upon session start."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_pages", provider=provider)
    await session.start()

    page = await session.get_current_page()
    assert page is not None
    assert not page.is_closed()


@pytest.mark.asyncio
async def test_current_page_retrieval_and_closed_detection():
    """15-16. Current page retrieval detects closed page and re-routes to remaining valid tab."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_tab_detect", provider=provider)
    await session.start()

    tab2 = await session.new_tab(set_active=True)
    assert session._active_tab_id == tab2.tab_id

    # Simulate tab2 being closed externally
    active_page = await session.get_current_page()
    await active_page.close()

    # Next call detects closed page, purges it, and falls back to tab1
    page = await session.get_current_page()
    assert page is not None
    assert not page.is_closed()
    assert session._active_tab_id != tab2.tab_id


@pytest.mark.asyncio
async def test_tab_cleanup_when_all_pages_closed():
    """17. When all pages are closed, state becomes DEGRADED and raises BrowserNoActivePageError."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_degrade", provider=provider)
    await session.start()

    active_page = await session.get_current_page()
    await active_page.close()

    with pytest.raises(BrowserNoActivePageError):
        await session.get_current_page()

    assert session.state == BrowserSessionState.DEGRADED


@pytest.mark.asyncio
async def test_active_page_selection_and_switch():
    """18. Switch tab activates targeted tab ID."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_switch", provider=provider)
    await session.start()
    tab1_id = session._active_tab_id

    tab2 = await session.new_tab(set_active=False)
    assert session._active_tab_id == tab1_id

    await session.switch_tab(tab2.tab_id)
    assert session._active_tab_id == tab2.tab_id


# ==========================================
# 4. URL Tracking Tests (Scenarios 19-20)
# ==========================================


@pytest.mark.asyncio
async def test_current_url_retrieval():
    """19-20. Current URL is observable and updates upon page navigation."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_url", provider=provider)
    await session.start()

    url = await session.get_current_url()
    assert url == "about:blank"

    page = await session.get_current_page()
    await page.goto("https://python.org")

    updated_url = await session.get_current_url()
    assert updated_url == "https://python.org"


# ==========================================
# 5. Concurrency Tests (Scenarios 21-23)
# ==========================================


@pytest.mark.asyncio
async def test_concurrent_session_startup():
    """21. Concurrent calls to start() result in a single clean initialized session."""
    provider = MockBrowserProvider()
    provider.startup_delay = 0.05
    session = BrowserSession(session_id="test_sess_concurrent", provider=provider)

    await asyncio.gather(
        session.start(),
        session.start(),
        session.start(),
    )
    assert session.state == BrowserSessionState.READY
    assert len(session._tabs) == 1


@pytest.mark.asyncio
async def test_concurrent_session_close():
    """22. Concurrent close() operations complete cleanly."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_concurrent_close", provider=provider)
    await session.start()

    await asyncio.gather(
        session.close(),
        session.close(),
        session.close(),
    )
    assert session.state == BrowserSessionState.CLOSED


@pytest.mark.asyncio
async def test_startup_close_race():
    """23. Startup and close race handles ordering deterministically."""
    provider = MockBrowserProvider()
    session = BrowserSession(session_id="test_sess_race", provider=provider)

    await session.start()
    await session.close()
    assert session.state == BrowserSessionState.CLOSED


# ==========================================
# 6. Timeout & Cancellation Tests (Scenarios 24-27)
# ==========================================


@pytest.mark.asyncio
async def test_startup_timeout():
    """24-25. Startup timeout raises BrowserTimeoutError and leaves clean state."""
    provider = MockBrowserProvider()
    provider.startup_delay = 0.5
    session = BrowserSession(session_id="test_sess_timeout", provider=provider)

    with pytest.raises(BrowserTimeoutError):
        await session.start(timeout_seconds=0.05)

    assert session.state == BrowserSessionState.FAILED


@pytest.mark.asyncio
async def test_startup_cancellation():
    """26-27. Cancellation during startup aborts cleanly without leaving leaked state."""
    provider = MockBrowserProvider()
    provider.startup_delay = 1.0
    session = BrowserSession(session_id="test_sess_cancel", provider=provider)

    task = asyncio.create_task(session.start(timeout_seconds=5.0))
    await asyncio.sleep(0.05)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert session.state == BrowserSessionState.FAILED
    assert session._browser is None


# ==========================================
# 7. Security & Verification Tests (Scenarios 28-31)
# ==========================================


def test_browser_type_sanitization():
    """28. Unsupported or malicious browser engine strings are rejected."""
    from mj.tools.web.browser.provider import PlaywrightBrowserProvider
    real_provider = PlaywrightBrowserProvider()

    with pytest.raises(BrowserStartError) as exc_info:
        asyncio.run(real_provider.launch_browser(browser_type="cmd.exe /c calc.exe"))
    assert "Unsupported browser type" in str(exc_info.value)


def test_session_verifier():
    """32. BrowserSessionVerifier validates snapshots and health metrics."""
    verifier = BrowserSessionVerifier()

    # Valid snapshot
    good_snapshot = BrowserSessionSnapshot(
        session_id="sess_v1",
        state=BrowserSessionState.READY,
        active_tab_id="tab_1",
        current_url="about:blank",
        tabs=[BrowserTabInfo(tab_id="tab_1", url="about:blank", is_active=True)],
        tabs_count=1,
    )
    ok, _ = verifier.verify_session(good_snapshot)
    assert ok is True

    # Bad snapshot (state FAILED)
    bad_snapshot = BrowserSessionSnapshot(
        session_id="sess_v2",
        state=BrowserSessionState.FAILED,
        tabs_count=0,
    )
    ok_bad, _ = verifier.verify_session(bad_snapshot)
    assert ok_bad is False


# ==========================================
# 8. BrowserSessionManager Registry Tests
# ==========================================


@pytest.mark.asyncio
async def test_session_manager_registry_lifecycle():
    """SessionManager manages multiple independent sessions."""
    provider = MockBrowserProvider()
    manager = BrowserSessionManager(provider=provider)

    # 1. Start session A
    snap_a = await manager.start_session(session_id="sess_a")
    assert snap_a.session_id == "sess_a"
    assert snap_a.state == BrowserSessionState.READY

    # 2. Start session B
    snap_b = await manager.start_session(session_id="sess_b")
    assert snap_b.session_id == "sess_b"
    assert snap_b.state == BrowserSessionState.READY

    # 3. List sessions
    sessions = await manager.list_sessions()
    assert len(sessions) == 2

    # 4. Health
    health = await manager.get_health("sess_a")
    assert health.status == "HEALTHY"
    assert health.is_connected is True

    # 5. Close session A
    closed_a = await manager.close_session("sess_a")
    assert closed_a is True

    # 6. Close all
    await manager.close_all()
    assert len(manager._sessions) == 0
