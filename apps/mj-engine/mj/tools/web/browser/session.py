"""Browser Session and BrowserSessionManager orchestrating browser lifecycle and tab state (Phase 2.16)."""

import asyncio
import uuid
from typing import Any

from mj.core.config import get_settings
from mj.core.logging import get_logger
from mj.domain.common import utc_now
from mj.tools.web.browser.errors import (
    BrowserNoActivePageError,
    BrowserPageClosedError,
    BrowserSessionClosedError,
    BrowserSessionNotFoundError,
    BrowserSessionStaleError,
    BrowserStartError,
    BrowserTabNotFoundError,
    BrowserTimeoutError,
    BrowserUnavailableError,
)
from mj.tools.web.browser.models import (
    BrowserHealthData,
    BrowserSessionSnapshot,
    BrowserSessionState,
    BrowserTabInfo,
)
from mj.tools.web.browser.provider import (
    BaseBrowserProvider,
    PlaywrightBrowserProvider,
)

logger = get_logger("mj.tools.web.browser.session")


class BrowserTab:
    """Internal wrapper tracking Playwright page lifecycle and metadata for a single tab."""

    def __init__(self, tab_id: str, page: Any) -> None:
        self.tab_id = tab_id
        self.page = page
        self.created_at = utc_now()
        self.last_activity = utc_now()

    def is_alive(self) -> bool:
        """Check whether the underlying Playwright page is still open and responsive."""
        if self.page is None:
            return False
        try:
            return not self.page.is_closed()
        except Exception:  # noqa: BLE001
            return False

    async def get_url(self) -> str:
        """Get the current URL of the page."""
        if not self.is_alive():
            return "about:blank"
        try:
            return self.page.url or "about:blank"
        except Exception:  # noqa: BLE001
            return "about:blank"

    async def get_title(self) -> str:
        """Get current title of the page."""
        if not self.is_alive():
            return ""
        try:
            return await self.page.title()
        except Exception:  # noqa: BLE001
            return ""

    async def to_tab_info(self, is_active: bool = False) -> BrowserTabInfo:
        """Convert to serializable BrowserTabInfo schema."""
        url = await self.get_url()
        title = await self.get_title()
        return BrowserTabInfo(
            tab_id=self.tab_id,
            url=url,
            title=title,
            is_active=is_active,
            created_at=self.created_at,
        )


class BrowserSession:
    """Manages the full lifecycle, context, tabs, and health of a single browser session."""

    def __init__(
        self,
        session_id: str,
        browser_type: str = "chromium",
        headless: bool = True,
        persistent: bool = False,
        user_data_dir: str | None = None,
        provider: BaseBrowserProvider | None = None,
    ) -> None:
        self.session_id = session_id
        self.browser_type = browser_type
        self.headless = headless
        self.persistent = persistent
        self.user_data_dir = user_data_dir
        self.provider = provider or PlaywrightBrowserProvider(default_headless=headless)

        self.state = BrowserSessionState.CREATED
        self.created_at = utc_now()
        self.last_activity = utc_now()

        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._tabs: dict[str, BrowserTab] = {}
        self._active_tab_id: str | None = None
        self._lock = asyncio.Lock()

    async def start(self, timeout_seconds: float = 30.0) -> None:
        """Launch browser, initialize context, open initial page, and transition to READY state."""
        async with self._lock:
            if self.state in (BrowserSessionState.READY, BrowserSessionState.RUNNING):
                logger.info("Browser session '%s' is already running and ready.", self.session_id)
                return

            self.state = BrowserSessionState.STARTING
            self.last_activity = utc_now()
            logger.info("Starting browser session '%s' (engine: %s, headless: %s)...", self.session_id, self.browser_type, self.headless)

            try:
                await asyncio.wait_for(
                    self._startup_sequence(timeout_seconds=timeout_seconds),
                    timeout=timeout_seconds,
                )
                self.state = BrowserSessionState.READY
                self.last_activity = utc_now()
                logger.info("Browser session '%s' successfully started.", self.session_id)

            except asyncio.CancelledError:
                self.state = BrowserSessionState.FAILED
                await self._cleanup_resources()
                logger.warning("Browser session '%s' startup was cancelled.", self.session_id)
                raise
            except (BrowserUnavailableError, BrowserStartError):
                self.state = BrowserSessionState.FAILED
                await self._cleanup_resources()
                raise
            except TimeoutError as err:
                self.state = BrowserSessionState.FAILED
                await self._cleanup_resources()
                raise BrowserTimeoutError("browser_startup", timeout_seconds) from err
            except Exception as err:
                self.state = BrowserSessionState.FAILED
                await self._cleanup_resources()
                logger.error("Failed to start browser session '%s': %s", self.session_id, err)
                raise BrowserStartError(str(err)) from err

    async def _startup_sequence(self, timeout_seconds: float) -> None:
        """Internal sequence to launch browser driver, context, and initial page."""
        # 1. Start Playwright driver
        self._playwright = await self.provider.start_playwright()

        # 2. Launch browser with bounded timeout
        self._browser = await self.provider.launch_browser(
            browser_type=self.browser_type,
            headless=self.headless,
            timeout_seconds=timeout_seconds,
            playwright_instance=self._playwright,
        )

        # 3. Create context
        self._context = await self.provider.create_context(
            browser=self._browser,
            user_data_dir=self.user_data_dir,
        )

        # 4. Create initial tab/page
        initial_page = await self.provider.create_page(self._context)
        tab_id = f"tab_{uuid.uuid4().hex[:8]}"
        initial_tab = BrowserTab(tab_id=tab_id, page=initial_page)
        self._tabs[tab_id] = initial_tab
        self._active_tab_id = tab_id

    async def get_current_page(self) -> Any:
        """Retrieve the live active Playwright Page object."""
        if self.state in (BrowserSessionState.CLOSED, BrowserSessionState.CLOSING):
            raise BrowserSessionClosedError(self.session_id)

        await self.refresh_state()

        if not self._active_tab_id or self._active_tab_id not in self._tabs:
            # Try to pick first alive tab
            alive_tabs = [t for t in self._tabs.values() if t.is_alive()]
            if alive_tabs:
                self._active_tab_id = alive_tabs[0].tab_id
            else:
                self.state = BrowserSessionState.DEGRADED
                raise BrowserNoActivePageError(self.session_id)

        active_tab = self._tabs[self._active_tab_id]
        if not active_tab.is_alive():
            del self._tabs[self._active_tab_id]
            self._active_tab_id = None
            alive_tabs = [t for t in self._tabs.values() if t.is_alive()]
            if alive_tabs:
                self._active_tab_id = alive_tabs[0].tab_id
                return self._tabs[self._active_tab_id].page
            self.state = BrowserSessionState.DEGRADED
            raise BrowserNoActivePageError(self.session_id)

        self.last_activity = utc_now()
        return active_tab.page

    async def get_current_url(self) -> str:
        """Return the current observable URL from the active tab."""
        page = await self.get_current_page()
        try:
            return page.url or "about:blank"
        except Exception:  # noqa: BLE001
            return "about:blank"

    async def new_tab(self, url: str | None = None, set_active: bool = True) -> BrowserTabInfo:
        """Create a new page/tab within the session context and optionally navigate to URL."""
        async with self._lock:
            if self.state != BrowserSessionState.READY and self.state != BrowserSessionState.RUNNING:
                if self.state == BrowserSessionState.CREATED:
                    await self.start()
                else:
                    raise BrowserSessionStaleError(self.session_id, f"Session is in state {self.state.value}")

            if not self._context:
                raise BrowserSessionStaleError(self.session_id, "Browser context is not initialized")

            page = await self.provider.create_page(self._context)
            if url:
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                except Exception as err:  # noqa: BLE001
                    logger.warning("Initial navigation for new tab failed: %s", err)

            tab_id = f"tab_{uuid.uuid4().hex[:8]}"
            tab = BrowserTab(tab_id=tab_id, page=page)
            self._tabs[tab_id] = tab

            if set_active or self._active_tab_id is None:
                self._active_tab_id = tab_id

            self.last_activity = utc_now()
            return await tab.to_tab_info(is_active=(self._active_tab_id == tab_id))

    async def close_tab(self, tab_id: str) -> None:
        """Close an individual tab by ID and update active tab tracking."""
        async with self._lock:
            if tab_id not in self._tabs:
                raise BrowserTabNotFoundError(tab_id, self.session_id)

            tab = self._tabs[tab_id]
            await self.provider.close_page(tab.page)
            del self._tabs[tab_id]

            if self._active_tab_id == tab_id:
                alive_tabs = [t for t in self._tabs.values() if t.is_alive()]
                self._active_tab_id = alive_tabs[0].tab_id if alive_tabs else None
                if not self._active_tab_id:
                    self.state = BrowserSessionState.DEGRADED

            self.last_activity = utc_now()

    async def switch_tab(self, tab_id: str) -> None:
        """Switch focus to the specified tab ID."""
        async with self._lock:
            if tab_id not in self._tabs:
                raise BrowserTabNotFoundError(tab_id, self.session_id)

            tab = self._tabs[tab_id]
            if not tab.is_alive():
                del self._tabs[tab_id]
                raise BrowserPageClosedError(tab_id)

            self._active_tab_id = tab_id
            try:
                await tab.page.bring_to_front()
            except Exception as err:  # noqa: BLE001
                logger.debug("bring_to_front notice for tab '%s': %s", tab_id, err)

            self.last_activity = utc_now()

    async def list_tabs(self) -> list[BrowserTabInfo]:
        """List all open, healthy tabs in this session."""
        await self.refresh_state()
        results: list[BrowserTabInfo] = []
        for tab_id, tab in list(self._tabs.items()):
            if tab.is_alive():
                is_active = (tab_id == self._active_tab_id)
                results.append(await tab.to_tab_info(is_active=is_active))
        return results

    async def refresh_state(self) -> None:
        """Inspect Playwright objects, purge closed tabs, and update session state."""
        # 1. Inspect browser connectivity
        if self._browser is None:
            if self.state not in (BrowserSessionState.CREATED, BrowserSessionState.CLOSED):
                self.state = BrowserSessionState.CLOSED
            return

        try:
            if not self._browser.is_connected():
                self.state = BrowserSessionState.FAILED
                return
        except Exception:  # noqa: BLE001
            self.state = BrowserSessionState.FAILED
            return

        # 2. Inspect tabs
        stale_tabs = [tid for tid, t in self._tabs.items() if not t.is_alive()]
        for tid in stale_tabs:
            del self._tabs[tid]

        if self._active_tab_id and self._active_tab_id not in self._tabs:
            alive_tabs = [t for t in self._tabs.values() if t.is_alive()]
            self._active_tab_id = alive_tabs[0].tab_id if alive_tabs else None

        if not self._tabs:
            if self.state == BrowserSessionState.READY:
                self.state = BrowserSessionState.DEGRADED
        else:
            if self.state == BrowserSessionState.DEGRADED:
                self.state = BrowserSessionState.READY

    async def get_snapshot(self) -> BrowserSessionSnapshot:
        """Generate a serializable snapshot of the current session state."""
        await self.refresh_state()
        tabs_info = await self.list_tabs()
        current_url = None

        if self._active_tab_id and self._active_tab_id in self._tabs:
            current_url = await self._tabs[self._active_tab_id].get_url()

        return BrowserSessionSnapshot(
            session_id=self.session_id,
            browser_type=self.browser_type,
            state=self.state,
            active_tab_id=self._active_tab_id,
            current_url=current_url,
            tabs=tabs_info,
            tabs_count=len(tabs_info),
            headless=self.headless,
            persistent=self.persistent,
            created_at=self.created_at,
            last_activity=self.last_activity,
            metadata={"user_data_dir": self.user_data_dir if self.user_data_dir else None},
        )

    async def get_health(self) -> BrowserHealthData:
        """Perform a live health check on the session."""
        await self.refresh_state()
        is_connected = False
        if self._browser is not None:
            try:
                is_connected = self._browser.is_connected()
            except Exception:  # noqa: BLE001
                is_connected = False

        has_context = self._context is not None
        has_active_page = False
        if self._active_tab_id and self._active_tab_id in self._tabs:
            has_active_page = self._tabs[self._active_tab_id].is_alive()

        alive_tabs_count = sum(1 for t in self._tabs.values() if t.is_alive())

        status = "HEALTHY"
        if not is_connected or self.state == BrowserSessionState.FAILED:
            status = "FAILED"
        elif self.state == BrowserSessionState.CLOSED:
            status = "CLOSED"
        elif not has_active_page or alive_tabs_count == 0 or self.state == BrowserSessionState.DEGRADED:
            status = "DEGRADED"

        return BrowserHealthData(
            session_id=self.session_id,
            state=self.state.value,
            is_connected=is_connected,
            has_context=has_context,
            has_active_page=has_active_page,
            tabs_count=alive_tabs_count,
            status=status,
            details={
                "browser_type": self.browser_type,
                "headless": self.headless,
                "active_tab_id": self._active_tab_id,
                "created_at": self.created_at.isoformat(),
                "last_activity": self.last_activity.isoformat(),
            },
        )

    async def close(self) -> None:
        """Gracefully terminate all pages, context, browser process, and Playwright driver."""
        async with self._lock:
            if self.state == BrowserSessionState.CLOSED:
                return

            self.state = BrowserSessionState.CLOSING
            self.last_activity = utc_now()
            logger.info("Closing browser session '%s'...", self.session_id)
            await self._cleanup_resources()
            self.state = BrowserSessionState.CLOSED
            logger.info("Browser session '%s' successfully closed.", self.session_id)

    async def _cleanup_resources(self) -> None:
        """Internal cleanup of all Playwright resources in reverse hierarchy."""
        # 1. Close tabs/pages
        for tab in list(self._tabs.values()):
            try:
                await self.provider.close_page(tab.page)
            except Exception as err:  # noqa: BLE001
                logger.debug("Tab cleanup notice: %s", err)
        self._tabs.clear()
        self._active_tab_id = None

        # 2. Close context
        if self._context is not None:
            try:
                await self.provider.close_context(self._context)
            except Exception as err:  # noqa: BLE001
                logger.debug("Context cleanup notice: %s", err)
            self._context = None

        # 3. Close browser
        if self._browser is not None:
            try:
                await self.provider.close_browser(self._browser)
            except Exception as err:  # noqa: BLE001
                logger.debug("Browser cleanup notice: %s", err)
            self._browser = None

        # 4. Stop Playwright
        if self._playwright is not None:
            try:
                await self.provider.stop_playwright(self._playwright)
            except Exception as err:  # noqa: BLE001
                logger.debug("Playwright driver stop notice: %s", err)
            self._playwright = None


class BrowserSessionManager:
    """Central registry and lifecycle manager for all browser automation sessions (Phase 2.16)."""

    def __init__(self, provider: BaseBrowserProvider | None = None) -> None:
        self.provider = provider or PlaywrightBrowserProvider()
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = asyncio.Lock()

    async def start_session(
        self,
        session_id: str = "default",
        browser_type: str | None = None,
        headless: bool | None = None,
        user_data_dir: str | None = None,
        timeout_seconds: float | None = None,
    ) -> BrowserSessionSnapshot:
        """Start a new browser session or reset an existing closed/failed session."""
        settings = get_settings()
        b_type = browser_type or settings.BROWSER_TYPE
        b_headless = headless if headless is not None else settings.BROWSER_HEADLESS
        b_timeout = timeout_seconds if timeout_seconds is not None else settings.BROWSER_STARTUP_TIMEOUT_SECONDS
        b_profile = user_data_dir or settings.BROWSER_USER_DATA_DIR

        async with self._lock:
            existing = self._sessions.get(session_id)
            if existing and existing.state in (BrowserSessionState.READY, BrowserSessionState.RUNNING):
                logger.info("Session '%s' is already active. Returning current snapshot.", session_id)
                return await existing.get_snapshot()

            session = BrowserSession(
                session_id=session_id,
                browser_type=b_type,
                headless=b_headless,
                persistent=bool(b_profile),
                user_data_dir=b_profile,
                provider=self.provider,
            )
            self._sessions[session_id] = session

        await session.start(timeout_seconds=b_timeout)
        return await session.get_snapshot()

    async def get_or_start_session(
        self,
        session_id: str = "default",
        browser_type: str | None = None,
        headless: bool | None = None,
        timeout_seconds: float | None = None,
    ) -> BrowserSessionSnapshot:
        """Retrieve existing healthy session or automatically start a new one."""
        async with self._lock:
            existing = self._sessions.get(session_id)

        if existing is not None:
            await existing.refresh_state()
            if existing.state in (BrowserSessionState.READY, BrowserSessionState.RUNNING):
                return await existing.get_snapshot()

        return await self.start_session(
            session_id=session_id,
            browser_type=browser_type,
            headless=headless,
            timeout_seconds=timeout_seconds,
        )

    def get_session(self, session_id: str = "default") -> BrowserSession | None:
        """Retrieve the BrowserSession instance by ID if registered."""
        return self._sessions.get(session_id)

    async def get_current_page(self, session_id: str = "default") -> Any:
        """Retrieve the active Playwright page for the requested session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)

        return await session.get_current_page()

    async def get_current_url(self, session_id: str = "default") -> str:
        """Retrieve the observable URL from the active page in session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)
        return await session.get_current_url()

    async def get_health(self, session_id: str = "default") -> BrowserHealthData:
        """Get live health metrics for a browser session."""
        session = self._sessions.get(session_id)
        if not session:
            return BrowserHealthData(
                session_id=session_id,
                state="NOT_FOUND",
                is_connected=False,
                has_context=False,
                has_active_page=False,
                tabs_count=0,
                status="FAILED",
                details={"error": "Session not found in registry"},
            )
        return await session.get_health()

    async def get_snapshot(self, session_id: str = "default") -> BrowserSessionSnapshot:
        """Get serializable snapshot for a session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)
        return await session.get_snapshot()

    async def new_tab(
        self,
        session_id: str = "default",
        url: str | None = None,
        set_active: bool = True,
    ) -> BrowserTabInfo:
        """Open a new tab in the requested session."""
        session = self._sessions.get(session_id)
        if not session:
            await self.get_or_start_session(session_id=session_id)
            session = self._sessions.get(session_id)
            if not session:
                raise BrowserSessionNotFoundError(session_id)
        return await session.new_tab(url=url, set_active=set_active)

    async def close_tab(self, tab_id: str, session_id: str = "default") -> BrowserSessionSnapshot:
        """Close an individual tab in the requested session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)
        await session.close_tab(tab_id=tab_id)
        return await session.get_snapshot()

    async def switch_tab(self, tab_id: str, session_id: str = "default") -> BrowserSessionSnapshot:
        """Switch active tab focus in the requested session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)
        await session.switch_tab(tab_id=tab_id)
        return await session.get_snapshot()

    async def list_tabs(self, session_id: str = "default") -> list[BrowserTabInfo]:
        """List open tabs in the requested session."""
        session = self._sessions.get(session_id)
        if not session:
            raise BrowserSessionNotFoundError(session_id)
        return await session.list_tabs()

    async def close_session(self, session_id: str = "default") -> bool:
        """Close and remove a browser session from the registry."""
        async with self._lock:
            session = self._sessions.pop(session_id, None)

        if session:
            await session.close()
            return True
        return False

    async def close_all(self) -> None:
        """Close and clean up all active browser sessions."""
        async with self._lock:
            all_sessions = list(self._sessions.values())
            self._sessions.clear()

        for session in all_sessions:
            try:
                await session.close()
            except Exception as err:  # noqa: BLE001
                logger.error("Error closing session '%s': %s", session.session_id, err)

    async def list_sessions(self) -> list[BrowserSessionSnapshot]:
        """Return snapshots of all tracked browser sessions."""
        snapshots: list[BrowserSessionSnapshot] = []
        async with self._lock:
            sessions = list(self._sessions.values())

        for s in sessions:
            try:
                snapshots.append(await s.get_snapshot())
            except Exception as err:  # noqa: BLE001
                logger.debug("Snapshot notice for session '%s': %s", s.session_id, err)
        return snapshots


_default_browser_session_manager: BrowserSessionManager | None = None


def get_default_browser_session_manager() -> BrowserSessionManager:
    """Return the singleton BrowserSessionManager instance."""
    global _default_browser_session_manager
    if _default_browser_session_manager is None:
        _default_browser_session_manager = BrowserSessionManager()
    return _default_browser_session_manager
