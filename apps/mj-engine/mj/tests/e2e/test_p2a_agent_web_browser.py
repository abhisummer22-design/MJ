"""End-to-End Agent integration tests for Web Search and Browser Automation (P2-A)."""

from typing import Any
import pytest

from mj.agent import AgentController, AgentStatus
from mj.domain.enums import DecisionType, RiskLevel, TaskStepStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
)
from mj.tools.web.browser.provider import BaseBrowserProvider
from mj.tools.web.browser.security import validate_browser_url
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser_tool import BrowserOpenUrlTool, BrowserReadPageTool, BrowserTool
from mj.tools.web.search.models import SearchResultItem, WebSearchArgs
from mj.tools.web.search.provider import BaseSearchProvider
from mj.tools.web.search.service import WebSearchService
from mj.tools.web.search_tool import WebSearchTool


class FakeSearchProvider(BaseSearchProvider):
    name: str = "fake"

    def __init__(self, predefined_results: list[SearchResultItem] | None = None) -> None:
        self.results = predefined_results or []

    async def search(self, *args, **kwargs) -> list[SearchResultItem]:
        return list(self.results)


class MockFakePage:
    def __init__(self, url: str = "https://example.com", title: str = "Example Domain") -> None:
        self.url = url
        self._title = title
        self._closed = False

    def is_closed(self) -> bool:
        return self._closed

    async def title(self) -> str:
        return self._title

    async def close(self) -> None:
        self._closed = True


class MockFakeBrowser:
    def __init__(self) -> None:
        self._connected = True

    def is_connected(self) -> bool:
        return self._connected

    async def close(self) -> None:
        self._connected = False


class MockFakeContext:
    def __init__(self) -> None:
        self._closed = False

    async def new_page(self) -> Any:
        return MockFakePage()

    async def close(self) -> None:
        self._closed = True


class MockFakePlaywright:
    async def stop(self) -> None:
        pass


class FakeBrowserProvider(BaseBrowserProvider):
    """Test-only simulated browser provider for E2E agent integration tests."""

    name: str = "fake"

    def __init__(self) -> None:
        self.current_url = "https://example.com"
        self.current_title = "Example Domain"
        self.page_text = "This domain is for use in illustrative examples in documents."

    async def start_playwright(self) -> Any:
        return MockFakePlaywright()

    async def launch_browser(self, *args, **kwargs) -> Any:
        return MockFakeBrowser()

    async def create_context(self, *args, **kwargs) -> Any:
        return MockFakeContext()

    async def create_page(self, *args, **kwargs) -> Any:
        return MockFakePage(url=self.current_url, title=self.current_title)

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
        action = args.action
        if action in (BrowserAction.OPEN_URL, BrowserAction.NAVIGATE):
            valid_url = validate_browser_url(args.url or "https://example.com")
            self.current_url = valid_url
            return BrowserActionResultData(
                action=action.value,
                url=self.current_url,
                title=self.current_title,
                status="COMPLETED",
                verified=True,
                evidence=f"Simulated navigation to {valid_url}",
            )
        elif action == BrowserAction.EXTRACT_TEXT:
            return BrowserActionResultData(
                action=action.value,
                url=self.current_url,
                title=self.current_title,
                extracted_text=self.page_text,
                status="COMPLETED",
                verified=True,
                evidence="Simulated text extraction",
            )
        return BrowserActionResultData(
            action=action.value,
            url=self.current_url,
            title=self.current_title,
            status="COMPLETED",
            verified=True,
            evidence=f"Simulated {action.value}",
        )


@pytest.fixture
def web_e2e_controller():
    """Create an AgentController with fake web and browser tool providers."""
    fake_search = FakeSearchProvider(
        predefined_results=[
            SearchResultItem(
                title="Python 3.12 Release Notes",
                url="https://docs.python.org/3.12/whatsnew/3.12.html",
                snippet="Python 3.12 is the latest stable release featuring improved performance.",
                source_domain="docs.python.org",
                rank=1,
            )
        ]
    )
    search_service = WebSearchService(provider=fake_search)
    search_tool = WebSearchTool(service=search_service)

    fake_browser = FakeBrowserProvider()
    browser_service = BrowserService(provider=fake_browser)
    browser_tool = BrowserTool(service=browser_service)
    open_url_tool = BrowserOpenUrlTool(service=browser_service)
    read_page_tool = BrowserReadPageTool(service=browser_service)

    registry = get_default_tool_registry()
    registry.register(search_tool)
    registry.register(browser_tool)
    registry.register(open_url_tool)
    registry.register(read_page_tool)

    return AgentController()


@pytest.mark.asyncio
async def test_e2e_web_search_flow():
    """Agent tool dispatcher executes web.search tool and validates result payload."""
    fake_search = FakeSearchProvider(
        predefined_results=[
            SearchResultItem(
                title="Python 3.12 Release Notes",
                url="https://docs.python.org/3.12/whatsnew/3.12.html",
                snippet="Python 3.12 is the latest stable release featuring improved performance.",
                source_domain="docs.python.org",
                rank=1,
            )
        ]
    )
    search_tool = WebSearchTool(service=WebSearchService(provider=fake_search))

    ctx = ExecutionContext(request_id="req_web_e2e", session_id="sess_web_e2e", task_id="task_web_e2e")
    result = await search_tool.execute(
        context=ctx,
        arguments={"query": "Python 3.12 release notes", "max_results": 3},
    )

    assert result["query"] == "Python 3.12 release notes"
    assert result["total_found"] == 1
    assert result["verified"] is True
    assert result["results"][0]["source_domain"] == "docs.python.org"


@pytest.mark.asyncio
async def test_e2e_browser_open_and_read_flow():
    """Agent tool dispatcher executes browser.open_url and browser.read_page in sequence."""
    fake_browser = FakeBrowserProvider()
    browser_service = BrowserService(provider=fake_browser)
    open_tool = BrowserOpenUrlTool(service=browser_service)
    read_tool = BrowserReadPageTool(service=browser_service)

    ctx = ExecutionContext(request_id="req_browser_e2e", session_id="sess_browser_e2e", task_id="task_browser_e2e")

    # Step 1: Open URL
    open_res = await open_tool.execute(context=ctx, arguments={"url": "https://example.com"})
    assert open_res["status"] == "COMPLETED"
    assert open_res["verified"] is True
    assert open_res["url"] == "https://example.com"

    # Step 2: Read Page
    read_res = await read_tool.execute(context=ctx, arguments={})
    assert read_res["status"] == "COMPLETED"
    assert read_res["verified"] is True
    assert "illustrative examples" in read_res["extracted_text"]


@pytest.mark.asyncio
async def test_e2e_browser_security_blocks_local_file_access():
    """Attempt to access local file:/// through browser tool is rejected by security validator."""
    from mj.tools.web.browser.errors import BrowserSecurityError

    fake_browser = FakeBrowserProvider()
    browser_service = BrowserService(provider=fake_browser)
    open_tool = BrowserOpenUrlTool(service=browser_service)

    ctx = ExecutionContext(request_id="req_sec_e2e", session_id="sess_sec_e2e")

    with pytest.raises(BrowserSecurityError) as exc_info:
        await open_tool.execute(context=ctx, arguments={"url": "file:///C:/Windows/System32/cmd.exe"})

    assert "Forbidden URL scheme" in str(exc_info.value)
