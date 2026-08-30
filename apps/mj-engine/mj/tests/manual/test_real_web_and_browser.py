"""Real-world live integration tests for Web Search and Playwright Browser Automation (P2-A)."""

import os
from pathlib import Path
import pytest

from mj.tools.web.browser.errors import BrowserSecurityError
from mj.tools.web.browser.models import BrowserAction, BrowserActionArgs
from mj.tools.web.browser.provider import PlaywrightBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.search.models import SafeSearchLevel
from mj.tools.web.search.provider import DuckDuckGoSearchProvider
from mj.tools.web.search.service import WebSearchService

try:
    import playwright
    PLAYWRIGHT_INSTALLED = True
except ImportError:
    PLAYWRIGHT_INSTALLED = False


# ==========================================
# 1. Real Live Web Search Validation
# ==========================================


@pytest.mark.asyncio
async def test_manual_real_duckduckgo_search():
    """Execute real live search against DuckDuckGo."""
    service = WebSearchService(provider=DuckDuckGoSearchProvider())
    result = await service.search(
        query="Python official programming language",
        max_results=3,
        safe_search=SafeSearchLevel.MODERATE,
    )

    assert result.status in ("COMPLETED", "EMPTY")
    if result.status == "COMPLETED" and result.results:
        first_item = result.results[0]
        assert first_item.title != ""
        assert first_item.url.startswith("http")


# ==========================================
# 2. Real Live Playwright Browser Validation
# ==========================================


@pytest.mark.skipif(not PLAYWRIGHT_INSTALLED, reason="Playwright package required for live browser tests")
@pytest.mark.asyncio
async def test_manual_real_playwright_open_url_and_read():
    """Launch real Playwright Chromium, navigate to example.com, and extract visible text."""
    provider = PlaywrightBrowserProvider(headless=True)
    service = BrowserService(provider=provider)

    try:
        # Step 1: Open URL
        try:
            open_res = await service.execute_action(
                BrowserActionArgs(action=BrowserAction.OPEN_URL, url="https://example.com", timeout_ms=8000)
            )
        except Exception as err:
            pytest.skip(f"Live internet navigation to example.com unreachable: {err}")

        assert open_res.status == "COMPLETED"
        assert open_res.verified is True
        assert open_res.title == "Example Domain"
        assert open_res.url == "https://example.com/"

        # Step 2: Extract text
        read_res = await service.execute_action(
            BrowserActionArgs(action=BrowserAction.EXTRACT_TEXT)
        )
        assert read_res.status == "COMPLETED"
        assert read_res.verified is True
        assert "documentation examples" in read_res.extracted_text.lower() or "example domain" in read_res.extracted_text.lower()

    finally:
        await service.close()


@pytest.mark.skipif(not PLAYWRIGHT_INSTALLED, reason="Playwright package required for live browser tests")
@pytest.mark.asyncio
async def test_manual_real_playwright_screenshot():
    """Capture real webpage screenshot and verify PNG creation on disk."""
    provider = PlaywrightBrowserProvider(headless=True)
    service = BrowserService(provider=provider)

    try:
        try:
            await service.execute_action(
                BrowserActionArgs(action=BrowserAction.OPEN_URL, url="https://example.com", timeout_ms=8000)
            )
        except Exception as err:
            pytest.skip(f"Live internet navigation unreachable: {err}")

        shot_res = await service.execute_action(
            BrowserActionArgs(action=BrowserAction.SCREENSHOT)
        )
        assert shot_res.status == "COMPLETED"
        assert shot_res.verified is True
        assert shot_res.screenshot_path is not None

        path = Path(shot_res.screenshot_path)
        assert path.exists()
        assert path.stat().st_size > 1000  # Valid PNG screenshot file

    finally:
        await service.close()


@pytest.mark.skipif(not PLAYWRIGHT_INSTALLED, reason="Playwright package required for live browser tests")
@pytest.mark.asyncio
async def test_manual_real_playwright_click():
    """Click a link on example.com and verify navigation state."""
    provider = PlaywrightBrowserProvider(headless=True)
    service = BrowserService(provider=provider)

    try:
        try:
            await service.execute_action(
                BrowserActionArgs(action=BrowserAction.OPEN_URL, url="https://example.com", timeout_ms=8000)
            )
        except Exception as err:
            pytest.skip(f"Live internet navigation unreachable: {err}")

        click_res = await service.execute_action(
            BrowserActionArgs(action=BrowserAction.CLICK, selector="a")
        )
        assert click_res.status == "COMPLETED"
        assert click_res.verified is True
        assert "iana" in click_res.url.lower() or "example" in click_res.url.lower()

    finally:
        await service.close()


@pytest.mark.asyncio
async def test_manual_real_browser_ssrf_rejection():

    """Ensure SSRF attacks are blocked before reaching real browser network layer."""
    provider = PlaywrightBrowserProvider(headless=True)
    service = BrowserService(provider=provider)

    try:
        with pytest.raises(BrowserSecurityError):
            await service.execute_action(
                BrowserActionArgs(action=BrowserAction.OPEN_URL, url="file:///C:/Windows/System32/cmd.exe")
            )

        with pytest.raises(BrowserSecurityError):
            await service.execute_action(
                BrowserActionArgs(action=BrowserAction.OPEN_URL, url="http://127.0.0.1:8765/health")
            )

    finally:
        await service.close()
