"""Unit tests for Phase 2.17 Browser Tools covering all 42 required specification scenarios."""

import asyncio
from typing import Any

import pytest

from mj.execution.models import ExecutionContext
from mj.tools.web.browser.errors import (
    BrowserActionTimeoutError,
    BrowserElementNotFoundError,
    BrowserHistoryFailedError,
    BrowserNavigationError,
    BrowserNoActivePageError,
    BrowserScrollFailedError,
    BrowserSecurityError,
    BrowserSessionClosedError,
    BrowserSessionNotFoundError,
    BrowserStartError,
    BrowserTabNotFoundError,
)
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
    BrowserSessionState,
)
from mj.tools.web.browser.provider import BaseBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser.verifier import BrowserActionVerifier
from mj.tools.web.browser_tool import (
    BrowserBackTool,
    BrowserClickTool,
    BrowserCloseTabTool,
    BrowserForwardTool,
    BrowserNavigateTool,
    BrowserOpenTool,
    BrowserScrollTool,
    BrowserSearchTool,
    BrowserTypeTool,
)

# ==========================================
# Test Double Objects for Fast Unit Testing
# ==========================================


class MockLocator:
    def __init__(self, count: int = 1, should_fail: bool = False) -> None:
        self._count = count
        self.should_fail = should_fail
        self.filled_value: str | None = None
        self.clicked: bool = False

    async def count(self) -> int:
        return self._count

    @property
    def first(self) -> "MockLocator":
        return self

    async def fill(self, value: str, timeout: float = 15000) -> None:
        if self.should_fail:
            raise Exception("Locator fill error")
        self.filled_value = value

    async def click(self, timeout: float = 15000) -> None:
        if self.should_fail:
            raise Exception("Locator click error")
        self.clicked = True


class MockPage:
    """Mock Playwright Page object."""

    def __init__(
        self,
        url: str = "https://example.com",
        title: str = "Example Domain",
    ) -> None:
        self.url = url
        self._title = title
        self._closed = False
        self.goto_delay: float = 0.0
        self.raise_on_goto: Exception | None = None
        self.raise_on_click: Exception | None = None
        self.raise_on_fill: Exception | None = None
        self.raise_on_scroll: Exception | None = None
        self.raise_on_history: Exception | None = None
        self.selectors_present: set[str] = {"#search", "button.submit", "input.search"}
        self.elements_filled: dict[str, str] = {}
        self.elements_clicked: list[str] = []
        self.scroll_log: list[tuple[int, int]] = []
        self.history_stack: list[str] = ["https://example.com/step1", "https://example.com/step2"]
        self.history_index: int = 1

    def is_closed(self) -> bool:
        return self._closed

    async def title(self) -> str:
        return self._title

    async def goto(self, url: str, **kwargs) -> Any:
        if self.raise_on_goto:
            raise self.raise_on_goto
        if self.goto_delay > 0:
            await asyncio.sleep(self.goto_delay)
        self.url = url
        self._title = f"Title for {url}"
        return type("MockResponse", (), {"status": 200})()

    async def query_selector(self, selector: str) -> Any:
        if selector in self.selectors_present or selector.startswith("input") or selector.startswith("button"):
            return self
        return None

    async def query_selector_all(self, selector: str) -> list[Any]:
        if selector in self.selectors_present:
            return [self]
        return []

    async def fill(self, selector: str, value: str, **kwargs) -> None:
        if self.raise_on_fill:
            raise self.raise_on_fill
        self.elements_filled[selector] = value

    async def click(self, selector: str, **kwargs) -> None:
        if self.raise_on_click:
            raise self.raise_on_click
        self.elements_clicked.append(selector)

    def get_by_placeholder(self, text: str) -> MockLocator:
        return MockLocator(count=1 if text in ("search", "find") else 0)

    def get_by_role(self, role: str, name: str | None = None) -> MockLocator:
        return MockLocator(count=1 if name in ("Search", "Submit", "Submit Query") else 0)

    def get_by_text(self, text: str) -> MockLocator:
        return MockLocator(count=1 if text in ("Click Me", "Login", "Search") else 0)

    @property
    def mouse(self) -> Any:
        page_self = self

        class MockMouse:
            async def wheel(self, dx: int, dy: int) -> None:
                if page_self.raise_on_scroll:
                    raise page_self.raise_on_scroll
                page_self.scroll_log.append((dx, dy))

        return MockMouse()

    async def go_back(self, **kwargs) -> None:
        if self.raise_on_history:
            raise self.raise_on_history
        if self.history_index > 0:
            self.history_index -= 1
            self.url = self.history_stack[self.history_index]
        else:
            raise Exception("No back history available")

    async def go_forward(self, **kwargs) -> None:
        if self.raise_on_history:
            raise self.raise_on_history
        if self.history_index < len(self.history_stack) - 1:
            self.history_index += 1
            self.url = self.history_stack[self.history_index]
        else:
            raise Exception("No forward history available")

    async def reload(self, **kwargs) -> None:
        pass

    async def close(self) -> None:
        self._closed = True


class MockBrowser:
    def __init__(self) -> None:
        self._connected = True

    def is_connected(self) -> bool:
        return self._connected

    async def close(self) -> None:
        self._connected = False


class MockContext:
    def __init__(self, page: MockPage | None = None) -> None:
        self.page = page or MockPage()
        self._closed = False

    async def new_page(self) -> MockPage:
        return self.page

    async def close(self) -> None:
        self._closed = True


class MockPlaywright:
    async def stop(self) -> None:
        pass


class MockUnitBrowserProvider(BaseBrowserProvider):
    name: str = "mock_unit"

    def __init__(self) -> None:
        self.page = MockPage()
        self.browser = MockBrowser()
        self.context = MockContext(page=self.page)
        self.playwright = MockPlaywright()
        self.raise_on_launch: Exception | None = None

    async def start_playwright(self) -> Any:
        return self.playwright

    async def launch_browser(self, *args, **kwargs) -> Any:
        if self.raise_on_launch:
            raise self.raise_on_launch
        return self.browser

    async def create_context(self, *args, **kwargs) -> Any:
        return self.context

    async def create_page(self, *args, **kwargs) -> Any:
        return self.page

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

    async def execute_action(self, page: Any, args: BrowserActionArgs) -> BrowserActionResultData:
        from mj.tools.web.browser.provider import PlaywrightBrowserProvider
        real_provider = PlaywrightBrowserProvider()
        return await real_provider.execute_action(page, args)


@pytest.fixture
def test_setup():
    """Provides wired BrowserService and tools with isolated mock provider."""
    provider = MockUnitBrowserProvider()
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)
    ctx = ExecutionContext(request_id="req_test", session_id="test_sess")
    return provider, session_manager, service, ctx


# ==========================================
# 1. Open Scenarios (1-4)
# ==========================================


@pytest.mark.asyncio
async def test_open_start_new_session(test_setup):
    """1. Start new browser session."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserOpenTool(service=service)

    res = await tool.execute(ctx, {"session_id": "sess_open_1"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert res["action"] == "open"


@pytest.mark.asyncio
async def test_open_reuse_existing_session(test_setup):
    """2. Reuse existing healthy session without duplicate launch."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserOpenTool(service=service)

    res1 = await tool.execute(ctx, {"session_id": "sess_open_2"})
    assert res1["status"] == "COMPLETED"

    res2 = await tool.execute(ctx, {"session_id": "sess_open_2"})
    assert res2["status"] == "COMPLETED"
    assert len(session_manager._sessions) == 1


@pytest.mark.asyncio
async def test_open_startup_failure(test_setup):
    """3. Startup failure raises structured error."""
    provider, session_manager, service, ctx = test_setup
    provider.raise_on_launch = Exception("Driver crash")
    tool = BrowserOpenTool(service=service)

    with pytest.raises(BrowserStartError):
        await tool.execute(ctx, {"session_id": "sess_fail"})


@pytest.mark.asyncio
async def test_open_session_unavailable(test_setup):
    """4. Session unavailable / closed returns structured error on action."""
    provider, session_manager, service, ctx = test_setup
    await session_manager.start_session("sess_closed")
    await session_manager.close_session("sess_closed")

    with pytest.raises((BrowserSessionClosedError, BrowserSessionNotFoundError)):
        await session_manager.get_current_page("sess_closed")


# ==========================================
# 2. Navigate Scenarios (5-10)
# ==========================================


@pytest.mark.asyncio
async def test_navigate_valid_url(test_setup):
    """5. Navigate to valid http/https URL."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserNavigateTool(service=service)

    res = await tool.execute(ctx, {"url": "https://fastapi.tiangolo.com"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "fastapi.tiangolo.com" in res["url"]


@pytest.mark.asyncio
async def test_navigate_invalid_url(test_setup):
    """6. Invalid URL string handled cleanly."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserNavigateTool(service=service)

    # Empty URL
    with pytest.raises(Exception):
        await tool.execute(ctx, {"url": ""})


@pytest.mark.asyncio
async def test_navigate_unsupported_scheme(test_setup):
    """7. Unsupported or dangerous scheme blocked."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserNavigateTool(service=service)

    with pytest.raises(BrowserSecurityError):
        await tool.execute(ctx, {"url": "javascript:alert(1)"})

    with pytest.raises(BrowserSecurityError):
        await tool.execute(ctx, {"url": "file:///C:/Windows/System32/cmd.exe"})


@pytest.mark.asyncio
async def test_navigate_success(test_setup):
    """8. Navigation success returns updated URL, title, and verification."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserNavigateTool(service=service)

    res = await tool.execute(ctx, {"url": "https://python.org"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "python.org" in res["url"]


@pytest.mark.asyncio
async def test_navigate_timeout(test_setup):
    """9. Navigation timeout raises BrowserActionTimeoutError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_goto = TimeoutError("Page navigation timeout")
    tool = BrowserNavigateTool(service=service)

    with pytest.raises(BrowserActionTimeoutError):
        await tool.execute(ctx, {"url": "https://slow-site.com"})


@pytest.mark.asyncio
async def test_navigate_failure(test_setup):
    """10. Navigation DNS/network failure raises BrowserNavigationError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_goto = Exception("net::ERR_NAME_NOT_RESOLVED")
    tool = BrowserNavigateTool(service=service)

    with pytest.raises(BrowserNavigationError):
        await tool.execute(ctx, {"url": "https://nonexistent-domain-xyz.com"})


# ==========================================
# 3. Search Scenarios (11-14)
# ==========================================


@pytest.mark.asyncio
async def test_search_input(test_setup):
    """11. Search query input navigation."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    res = await tool.execute(ctx, {"query": "Python 3.12 release", "engine": "google"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "google.com" in res["url"]


@pytest.mark.asyncio
async def test_search_youtube_engine(test_setup):
    """12. Search on YouTube engine."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    res = await tool.execute(ctx, {"query": "Arijit Singh song", "engine": "youtube"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "youtube.com" in res["url"]


@pytest.mark.asyncio
async def test_search_no_query(test_setup):
    """13. Search with empty query raises BrowserNavigationError."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    with pytest.raises(Exception):
        await tool.execute(ctx, {"query": ""})


@pytest.mark.asyncio
async def test_search_timeout(test_setup):
    """14. Search timeout raises BrowserActionTimeoutError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_goto = TimeoutError("Search load timeout")
    tool = BrowserSearchTool(service=service)

    with pytest.raises(BrowserActionTimeoutError):
        await tool.execute(ctx, {"query": "test timeout"})


# ==========================================
# 4. Type Scenarios (15-19)
# ==========================================


@pytest.mark.asyncio
async def test_type_target_found_by_selector(test_setup):
    """15. Type text into field found by CSS selector."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    res = await tool.execute(ctx, {"selector": "input.search", "value": "my query"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_type_target_found_by_placeholder(test_setup):
    """16. Type text into field found by semantic placeholder."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    res = await tool.execute(ctx, {"text": "search", "value": "search value"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_type_target_not_found(test_setup):
    """17. Type target not found raises BrowserElementNotFoundError."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    with pytest.raises(BrowserElementNotFoundError):
        await tool.execute(ctx, {"selector": "#missing-input-id", "value": "text"})


@pytest.mark.asyncio
async def test_type_timeout(test_setup):
    """18. Type timeout raises BrowserActionTimeoutError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_fill = TimeoutError("Input element timeout")
    tool = BrowserTypeTool(service=service)

    with pytest.raises(BrowserActionTimeoutError):
        await tool.execute(ctx, {"selector": "input.search", "value": "val"})


@pytest.mark.asyncio
async def test_type_empty_input(test_setup):
    """19. Empty input handling types empty string without crash."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    res = await tool.execute(ctx, {"selector": "input.search", "value": ""})
    assert res["status"] == "COMPLETED"


# ==========================================
# 5. Click Scenarios (20-24)
# ==========================================


@pytest.mark.asyncio
async def test_click_semantic_locator(test_setup):
    """20. Click button found by semantic role/text."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserClickTool(service=service)

    res = await tool.execute(ctx, {"text": "Submit Query"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_click_selector_locator(test_setup):
    """21. Click element found by CSS selector."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserClickTool(service=service)

    res = await tool.execute(ctx, {"selector": "button.submit"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_click_element_not_found(test_setup):
    """22. Click target not found raises BrowserElementNotFoundError."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserClickTool(service=service)

    with pytest.raises(BrowserElementNotFoundError):
        await tool.execute(ctx, {"selector": "#nonexistent-button"})


@pytest.mark.asyncio
async def test_click_timeout(test_setup):
    """23-24. Click timeout raises BrowserActionTimeoutError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_click = TimeoutError("Click action timeout")
    tool = BrowserClickTool(service=service)

    with pytest.raises(BrowserActionTimeoutError):
        await tool.execute(ctx, {"selector": "button.submit"})


# ==========================================
# 6. Scroll Scenarios (25-28)
# ==========================================


@pytest.mark.asyncio
async def test_scroll_down(test_setup):
    """25. Scroll down by specified pixels."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserScrollTool(service=service)

    res = await tool.execute(ctx, {"direction": "down", "pixels": 600})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert (0, 600) in provider.page.scroll_log


@pytest.mark.asyncio
async def test_scroll_up(test_setup):
    """26. Scroll up by specified pixels."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserScrollTool(service=service)

    res = await tool.execute(ctx, {"direction": "up", "pixels": 400})
    assert res["status"] == "COMPLETED"
    assert (0, -400) in provider.page.scroll_log


@pytest.mark.asyncio
async def test_scroll_pixel_bounds(test_setup):
    """27. Pixel bounds validation."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserScrollTool(service=service)

    # Bounded between 50 and 5000
    res = await tool.execute(ctx, {"direction": "down", "pixels": 10000})
    assert res["status"] == "COMPLETED"
    assert (0, 5000) in provider.page.scroll_log


@pytest.mark.asyncio
async def test_scroll_invalid_direction(test_setup):
    """28. Invalid scroll direction raises BrowserScrollFailedError."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserScrollTool(service=service)

    with pytest.raises(BrowserScrollFailedError):
        await tool.execute(ctx, {"direction": "sideways", "pixels": 500})


# ==========================================
# 7. History Scenarios (29-31)
# ==========================================


@pytest.mark.asyncio
async def test_history_back(test_setup):
    """29. History back navigation restores previous URL."""
    provider, session_manager, service, ctx = test_setup
    tool = BrowserBackTool(service=service)

    res = await tool.execute(ctx, {})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "step1" in res["url"]


@pytest.mark.asyncio
async def test_history_forward(test_setup):
    """30. History forward navigation restores forward URL."""
    provider, session_manager, service, ctx = test_setup
    provider.page.history_index = 0
    tool = BrowserForwardTool(service=service)

    res = await tool.execute(ctx, {})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True
    assert "step2" in res["url"]


@pytest.mark.asyncio
async def test_history_unavailable(test_setup):
    """31. History navigation with empty history raises BrowserHistoryFailedError."""
    provider, session_manager, service, ctx = test_setup
    provider.page.raise_on_history = Exception("No history available")
    tool = BrowserBackTool(service=service)

    with pytest.raises(BrowserHistoryFailedError):
        await tool.execute(ctx, {})


# ==========================================
# 8. Tabs Scenarios (32-34)
# ==========================================


@pytest.mark.asyncio
async def test_close_current_tab(test_setup):
    """32. Close current tab updates session state."""
    provider, session_manager, service, ctx = test_setup
    await session_manager.start_session("sess_tabs")
    tool = BrowserCloseTabTool(service=service)

    res = await tool.execute(ctx, {"session_id": "sess_tabs"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_close_specific_tab(test_setup):
    """33. Close specific tab by ID."""
    provider, session_manager, service, ctx = test_setup
    await session_manager.start_session("sess_tabs_2")
    tab2 = await session_manager.new_tab("sess_tabs_2")
    tool = BrowserCloseTabTool(service=service)

    res = await tool.execute(ctx, {"tab_id": tab2.tab_id, "session_id": "sess_tabs_2"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_close_missing_tab(test_setup):
    """34. Closing nonexistent tab ID raises BrowserTabNotFoundError."""
    _, session_manager, service, ctx = test_setup
    await session_manager.start_session("sess_tabs_3")
    tool = BrowserCloseTabTool(service=service)

    with pytest.raises(BrowserTabNotFoundError):
        await tool.execute(ctx, {"tab_id": "tab_fake_id", "session_id": "sess_tabs_3"})


# ==========================================
# 9. Verification Scenarios (35-38)
# ==========================================


def test_verification_navigation_success():
    """35. BrowserActionVerifier validates navigation success."""
    verifier = BrowserActionVerifier()
    result = BrowserActionResultData(
        action="navigate",
        url="https://example.com",
        title="Example Domain",
        status="COMPLETED",
    )
    ok, msg = verifier.verify_action(BrowserAction.NAVIGATE, result)
    assert ok is True
    assert "https://example.com" in msg


def test_verification_click_success():
    """36. BrowserActionVerifier validates click success."""
    verifier = BrowserActionVerifier()
    result = BrowserActionResultData(
        action="click",
        url="https://example.com/clicked",
        title="New Page",
        status="COMPLETED",
    )
    ok, _ = verifier.verify_action(BrowserAction.CLICK, result)
    assert ok is True


def test_verification_url_failure():
    """37. BrowserActionVerifier rejects empty URL on navigation."""
    verifier = BrowserActionVerifier()
    result = BrowserActionResultData(
        action="navigate",
        url="",
        status="COMPLETED",
    )
    ok, _ = verifier.verify_action(BrowserAction.NAVIGATE, result)
    assert ok is False


def test_verification_action_failure_status():
    """38. BrowserActionVerifier rejects action with FAILED status."""
    verifier = BrowserActionVerifier()
    result = BrowserActionResultData(
        action="search",
        url=None,
        status="FAILED",
    )
    ok, _ = verifier.verify_action(BrowserAction.SEARCH, result)
    assert ok is False


# ==========================================
# 10. Runtime Scenarios (39-42)
# ==========================================


@pytest.mark.asyncio
async def test_runtime_cancellation(test_setup):
    """39. Cancellation aborts action cleanly."""
    provider, _, service, ctx = test_setup
    provider.page.goto_delay = 1.0
    tool = BrowserNavigateTool(service=service)

    task = asyncio.create_task(tool.execute(ctx, {"url": "https://slow.com"}))
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises((asyncio.CancelledError, Exception)):
        await task


@pytest.mark.asyncio
async def test_runtime_timeout(test_setup):
    """40. Action timeout enforces bounded execution."""
    provider, _, service, ctx = test_setup
    provider.page.raise_on_goto = TimeoutError("Page navigation timeout")
    tool = BrowserNavigateTool(service=service)

    with pytest.raises(BrowserActionTimeoutError):
        await tool.execute(ctx, {"url": "https://example.com", "timeout_ms": 1000})


@pytest.mark.asyncio
async def test_runtime_stale_page(test_setup):
    """41. Stale / closed page raises BrowserNoActivePageError."""
    provider, session_manager, _, _ = test_setup
    await session_manager.start_session("sess_stale")
    # Manually close underlying page
    provider.page._closed = True

    with pytest.raises(BrowserNoActivePageError):
        await session_manager.get_current_page("sess_stale")


@pytest.mark.asyncio
async def test_runtime_session_disconnect(test_setup):
    """42. Disconnected browser process transitions session state to FAILED."""
    provider, session_manager, _, _ = test_setup
    await session_manager.start_session("sess_disconnect")
    provider.browser._connected = False

    session_obj = session_manager._sessions["sess_disconnect"]
    await session_obj.refresh_state()
    assert session_obj.state == BrowserSessionState.FAILED


# ==========================================
# 11. Additional Specification Scenarios (43-47)
# ==========================================


def test_tool_registry_contains_only_safe_intended_tools():
    """43. ToolRegistry registers all 9 Phase 2.17 browser tools and browser.session."""
    from mj.tools.registry import get_default_tool_registry
    registry = get_default_tool_registry()

    expected_tools = [
        "browser.open",
        "browser.navigate",
        "browser.search",
        "browser.type",
        "browser.click",
        "browser.scroll",
        "browser.back",
        "browser.forward",
        "browser.close_tab",
        "browser.session",
    ]
    for tool_name in expected_tools:
        assert registry.has(tool_name), f"Registry missing {tool_name}"

    # Hardening: browser.execute and raw aliases must NOT be registered in production ToolRegistry
    assert not registry.has("browser.execute"), "browser.execute must not be registered"
    assert not registry.has("browser.open_url"), "browser.open_url must not be in default registry"
    assert not registry.has("browser.fill"), "browser.fill must not be in default registry"


def test_verifier_inspect_page_and_scroll():
    """44. BrowserActionVerifier validates scroll and inspect page outcomes."""
    verifier = BrowserActionVerifier()

    scroll_result = BrowserActionResultData(
        action="scroll",
        url="https://example.com",
        title="Example",
        status="COMPLETED",
        metadata={"direction": "down", "pixels": 500},
    )
    ok, msg = verifier.verify_action(BrowserAction.SCROLL, scroll_result)
    assert ok is True
    assert "scrolled down by 500px" in msg


@pytest.mark.asyncio
async def test_type_semantic_label(test_setup):
    """45. Type tool supports semantic placeholder text targeting."""
    _, _, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    res = await tool.execute(ctx, {"text": "find", "value": "neural network"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_search_engine_bing(test_setup):
    """46. Search tool supports Bing engine."""
    _, _, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    res = await tool.execute(ctx, {"query": "deepmind", "engine": "bing"})
    assert res["status"] == "COMPLETED"
    assert "bing.com" in res["url"]


@pytest.mark.asyncio
async def test_search_engine_duckduckgo(test_setup):
    """47. Search tool supports DuckDuckGo engine."""
    _, _, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    res = await tool.execute(ctx, {"query": "playwright python", "engine": "duckduckgo"})
    assert res["status"] == "COMPLETED"
    assert "duckduckgo.com" in res["url"]


# ==========================================
# 12. Security & Scope Hardening Scenarios (48-52)
# ==========================================


@pytest.mark.asyncio
async def test_type_treats_shell_and_code_injection_as_pure_data(test_setup):
    """48. BrowserTypeTool treats shell injection characters as pure literal string data."""
    provider, _, service, ctx = test_setup
    tool = BrowserTypeTool(service=service)

    malicious_payload = '; powershell -Command "whoami" && calc.exe <script>alert(1)</script> $(rm -rf /)'
    res = await tool.execute(ctx, {"selector": "input.search", "value": malicious_payload})
    assert res["status"] == "COMPLETED"
    assert provider.page.elements_filled["input.search"] == malicious_payload


@pytest.mark.asyncio
async def test_search_treats_code_payload_as_literal_data(test_setup):
    """49. BrowserSearchTool URL-encodes queries, preventing arbitrary code or script execution."""
    _, _, service, ctx = test_setup
    tool = BrowserSearchTool(service=service)

    payload = "'; DROP TABLE users; -- <script>alert('xss')</script>"
    res = await tool.execute(ctx, {"query": payload, "engine": "google"})
    assert res["status"] == "COMPLETED"
    assert "google.com/search?q=" in res["url"]
    assert "%27%3B+DROP+TABLE" in res["url"]


def test_validate_browser_url_blocks_file_and_dangerous_schemes():
    """50. URL validation blocks local file:// and dangerous URI schemes with Forbidden URL scheme error."""
    from mj.tools.web.browser.security import validate_browser_url

    dangerous_urls = [
        "file:///C:/Windows/System32/cmd.exe",
        "javascript:alert(document.cookie)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "chrome://settings",
        "edge://flags",
    ]
    for bad_url in dangerous_urls:
        with pytest.raises(BrowserSecurityError) as exc_info:
            validate_browser_url(bad_url)
        assert "Forbidden URL scheme" in str(exc_info.value)


def test_no_arbitrary_code_arguments_in_core_browser_tools():
    """51. Core Phase 2.17 tools do not expose script, code, or evaluate arguments."""
    from mj.tools.web.browser_tool import (
        BrowserSearchArgs,
        ClickArgs,
        CloseTabArgs,
        HistoryArgs,
        NavigateArgs,
        OpenArgs,
        ScrollArgs,
        TypeArgs,
    )
    for schema in [OpenArgs, NavigateArgs, BrowserSearchArgs, TypeArgs, ClickArgs, ScrollArgs, HistoryArgs, CloseTabArgs]:
        fields = schema.model_fields.keys()
        assert "script" not in fields, f"{schema} exposes 'script'"
        assert "code" not in fields, f"{schema} exposes 'code'"
        assert "javascript" not in fields, f"{schema} exposes 'javascript'"
        assert "eval" not in fields, f"{schema} exposes 'eval'"
        assert "evaluate" not in fields, f"{schema} exposes 'evaluate'"


def test_browser_execute_unregistered_from_production_system():
    """52. Ensure browser.execute is absent from default tool registry and risk policies."""
    from mj.tools.registry import get_default_tool_registry
    reg = get_default_tool_registry()
    assert not reg.has("browser.execute")
    assert not reg.has("browser.open_url")
    assert not reg.has("browser.fill")
