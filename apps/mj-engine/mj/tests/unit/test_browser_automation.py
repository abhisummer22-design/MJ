"""Unit tests for Browser Automation capability (P2-A)."""

import asyncio
from pathlib import Path
from typing import Any
import pytest

from mj.execution.models import ExecutionContext
from mj.tools.web.browser.errors import (
    BrowserActionTimeoutError,
    BrowserElementNotFoundError,
    BrowserNavigationError,
    BrowserSecurityError,
)
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
    BrowserPageInfo,
)
from mj.tools.web.browser.provider import BaseBrowserProvider
from mj.tools.web.browser.security import (
    get_safe_screenshot_path,
    sanitize_extracted_text,
    validate_browser_url,
)
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.verifier import BrowserActionVerifier
from mj.tools.web.browser_tool import (
    BrowserClickTool,
    BrowserFillTool,
    BrowserOpenUrlTool,
    BrowserReadPageTool,
    BrowserScreenshotTool,
    BrowserTool,
)


# ==========================================
# Test-Only Fake Provider (Tests only)
# ==========================================


class MockFakePage:
    """Simulated Playwright Page object for unit tests."""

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
    """Test-only simulated browser provider."""

    name: str = "fake"

    def __init__(self) -> None:
        self.current_url = "https://example.com"
        self.current_title = "Simulated Page Title"
        self.page_text = "This domain is for use in illustrative examples in documents."
        self.raise_error: Exception | None = None
        self.call_count = 0
        self.closed = False

    async def start_playwright(self) -> Any:
        return MockFakePlaywright()

    async def launch_browser(self, *args, **kwargs) -> Any:
        if self.raise_error:
            raise self.raise_error
        return MockFakeBrowser()

    async def create_context(self, *args, **kwargs) -> Any:
        if self.raise_error:
            raise self.raise_error
        return MockFakeContext()

    async def create_page(self, *args, **kwargs) -> Any:
        if self.raise_error:
            raise self.raise_error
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
        self.closed = True

    async def stop_playwright(self, playwright: Any) -> None:
        if playwright:
            await playwright.stop()

    async def execute_action(self, page: Any, args: BrowserActionArgs) -> BrowserActionResultData:
        self.call_count += 1
        if self.raise_error:
            raise self.raise_error

        action = args.action

        if action in (BrowserAction.OPEN_URL, BrowserAction.NAVIGATE):
            if not args.url:
                raise BrowserNavigationError("<none>", "Navigation requires target URL.")
            valid_url = validate_browser_url(args.url)
            self.current_url = valid_url
            self.current_title = "Simulated Page Title"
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

        elif action == BrowserAction.INSPECT_PAGE:
            return BrowserActionResultData(
                action=action.value,
                url=self.current_url,
                title=self.current_title,
                page_info=BrowserPageInfo(
                    url=self.current_url,
                    title=self.current_title,
                    content_length=len(self.page_text),
                    headings=["Main Heading", "Subheading"],
                ),
                status="COMPLETED",
                verified=True,
                evidence="Simulated page inspection",
            )

        elif action == BrowserAction.SCREENSHOT:
            save_path = get_safe_screenshot_path(args.screenshot_path)
            save_path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            return BrowserActionResultData(
                action=action.value,
                url=self.current_url,
                title=self.current_title,
                screenshot_path=str(save_path),
                status="COMPLETED",
                verified=True,
                evidence=f"Simulated screenshot at {save_path}",
            )

        elif action == BrowserAction.CLOSE:
            self.closed = True
            return BrowserActionResultData(
                action=action.value,
                url=None,
                title=None,
                status="COMPLETED",
                verified=True,
                evidence="Simulated browser closed",
            )

        else:
            return BrowserActionResultData(
                action=action.value,
                url=self.current_url,
                title=self.current_title,
                status="COMPLETED",
                verified=True,
                evidence=f"Simulated {action.value}",
            )


# ==========================================
# 1. Schema & Validation Tests
# ==========================================


def test_browser_action_args_valid():
    """BrowserActionArgs defaults and URL normalization."""
    args = BrowserActionArgs(
        action=BrowserAction.OPEN_URL,
        url="example.com",
    )
    assert args.action == BrowserAction.OPEN_URL
    assert args.url == "https://example.com"


def test_browser_action_args_url_normalization():
    """Prepends https:// if schema is missing."""
    args = BrowserActionArgs(
        action=BrowserAction.NAVIGATE,
        url="docs.python.org/3/",
    )
    assert args.url == "https://docs.python.org/3/"


def test_browser_action_args_bounds():
    """max_length and timeout_ms bounds are enforced."""
    with pytest.raises(ValueError):
        BrowserActionArgs(action=BrowserAction.OPEN_URL, max_length=50)

    with pytest.raises(ValueError):
        BrowserActionArgs(action=BrowserAction.OPEN_URL, timeout_ms=500)


# ==========================================
# 2. Browser Security & Secret Redaction
# ==========================================


def test_validate_browser_url_safe():
    """Valid internet HTTPS URLs pass security validation."""
    assert validate_browser_url("https://www.google.com") == "https://www.google.com"
    assert validate_browser_url("http://example.com") == "http://example.com"


def test_validate_browser_url_blocks_file_scheme():
    """file:// access is strictly blocked."""
    with pytest.raises(BrowserSecurityError) as exc_info:
        validate_browser_url("file:///C:/Windows/System32/drivers/etc/hosts")
    assert "Forbidden URL scheme" in str(exc_info.value)


def test_validate_browser_url_blocks_localhost():
    """localhost and loopback IPs are blocked."""
    with pytest.raises(BrowserSecurityError):
        validate_browser_url("http://localhost:3000")

    with pytest.raises(BrowserSecurityError):
        validate_browser_url("http://127.0.0.1:8765/status")


def test_validate_browser_url_blocks_private_networks():
    """Private network IPs are blocked."""
    with pytest.raises(BrowserSecurityError):
        validate_browser_url("http://192.168.1.1")

    with pytest.raises(BrowserSecurityError):
        validate_browser_url("http://10.0.0.1")


def test_sanitize_extracted_text_masks_secrets():
    """Tokens and session keys are sanitized from extracted text."""
    dirty_text = "Here is the api_key: sk-1234567890abcdef and mj_sess_0123456789abcdef0123456789abcdef"
    clean_text = sanitize_extracted_text(dirty_text)
    assert "sk-1234567890abcdef" not in clean_text
    assert "[REDACTED_SECRET]" in clean_text


def test_get_safe_screenshot_path():
    """Screenshot paths are contained within project data directory."""
    path = get_safe_screenshot_path()
    assert "screenshots" in str(path).lower()
    assert path.suffix == ".png"


# ==========================================
# 3. Provider & Verifier Unit Tests
# ==========================================


@pytest.mark.asyncio
async def test_fake_browser_open_url_and_read():
    """FakeBrowserProvider simulates navigation and text extraction."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)

    # 1. Open URL
    nav_res = await service.execute_action(
        BrowserActionArgs(action=BrowserAction.OPEN_URL, url="https://example.com")
    )
    assert nav_res.status == "COMPLETED"
    assert nav_res.verified is True
    assert nav_res.url == "https://example.com"
    assert nav_res.title == "Simulated Page Title"

    # 2. Extract Text
    read_res = await service.execute_action(
        BrowserActionArgs(action=BrowserAction.EXTRACT_TEXT)
    )
    assert read_res.status == "COMPLETED"
    assert read_res.verified is True
    assert "illustrative examples" in read_res.extracted_text


@pytest.mark.asyncio
async def test_fake_browser_inspect_page():
    """Inspect page returns page metadata and headings."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)

    res = await service.execute_action(
        BrowserActionArgs(action=BrowserAction.INSPECT_PAGE)
    )
    assert res.status == "COMPLETED"
    assert res.page_info is not None
    assert res.page_info.headings == ["Main Heading", "Subheading"]


@pytest.mark.asyncio
async def test_fake_browser_screenshot():
    """Screenshot captures simulated file and verifies disk presence."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)

    res = await service.execute_action(
        BrowserActionArgs(action=BrowserAction.SCREENSHOT)
    )
    assert res.status == "COMPLETED"
    assert res.verified is True
    assert res.screenshot_path is not None
    assert Path(res.screenshot_path).exists()


@pytest.mark.asyncio
async def test_fake_browser_close():
    """Close terminates active browser session."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)

    res = await service.execute_action(
        BrowserActionArgs(action=BrowserAction.CLOSE)
    )
    assert res.status == "COMPLETED"
    assert provider.closed is True


def test_browser_action_verifier():
    """BrowserActionVerifier verifies outcomes based on state."""
    verifier = BrowserActionVerifier()

    # Success navigation
    res = BrowserActionResultData(
        action="open_url",
        url="https://example.com",
        title="Example",
        status="COMPLETED",
    )
    verified, msg = verifier.verify_action(BrowserAction.OPEN_URL, res)
    assert verified is True

    # Failed navigation
    bad_res = BrowserActionResultData(
        action="open_url",
        url="",
        status="FAILED",
    )
    verified_bad, _ = verifier.verify_action(BrowserAction.OPEN_URL, bad_res)
    assert verified_bad is False


# ==========================================
# 4. BaseTool Wrappers Tests
# ==========================================


@pytest.mark.asyncio
async def test_browser_generic_tool():
    """BrowserTool generic execute dispatch."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)
    tool = BrowserTool(service=service)

    ctx = ExecutionContext(request_id="req_test", session_id="sess_test")
    raw = await tool.execute(
        context=ctx,
        arguments={"action": "open_url", "url": "https://example.com"},
    )
    assert raw["status"] == "COMPLETED"
    assert raw["verified"] is True
    assert raw["url"] == "https://example.com"


@pytest.mark.asyncio
async def test_browser_specialized_tools():
    """BrowserOpenUrlTool and BrowserReadPageTool aliases execute cleanly."""
    provider = FakeBrowserProvider()
    service = BrowserService(provider=provider)
    open_tool = BrowserOpenUrlTool(service=service)
    read_tool = BrowserReadPageTool(service=service)
    shot_tool = BrowserScreenshotTool(service=service)
    click_tool = BrowserClickTool(service=service)
    fill_tool = BrowserFillTool(service=service)

    ctx = ExecutionContext(request_id="req_test", session_id="sess_test")

    res_open = await open_tool.execute(ctx, {"url": "https://example.com"})
    assert res_open["status"] == "COMPLETED"

    res_read = await read_tool.execute(ctx, {})
    assert res_read["status"] == "COMPLETED"
    assert res_read["extracted_text"] is not None

    res_shot = await shot_tool.execute(ctx, {})
    assert res_shot["status"] == "COMPLETED"

    res_click = await click_tool.execute(ctx, {"selector": "button.submit"})
    assert res_click["status"] == "COMPLETED"

    res_fill = await fill_tool.execute(ctx, {"selector": "input#query", "value": "test query"})
    assert res_fill["status"] == "COMPLETED"
