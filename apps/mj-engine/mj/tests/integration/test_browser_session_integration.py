"""Integration tests for Phase 2.16 Browser Session Manager wiring and REST API."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.tools.registry import get_default_tool_registry
from mj.tools.web.browser.models import BrowserSessionState
from mj.tools.web.browser.provider import BaseBrowserProvider
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
from mj.tools.web.browser_tool import BrowserSessionTool

# ==========================================
# Test-Only Mock Provider for Integration
# ==========================================


class MockPage:
    def __init__(self, url: str = "about:blank") -> None:
        self.url = url
        self._closed = False

    def is_closed(self) -> bool:
        return self._closed

    async def title(self) -> str:
        return "Integration Blank Page"

    async def goto(self, url: str, **kwargs) -> None:
        self.url = url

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
    def __init__(self) -> None:
        self._closed = False

    async def new_page(self) -> MockPage:
        return MockPage()

    async def close(self) -> None:
        self._closed = True


class MockPlaywright:
    async def stop(self) -> None:
        pass


class MockIntegrationBrowserProvider(BaseBrowserProvider):
    name: str = "mock_integration"

    def __init__(self) -> None:
        self.playwright = MockPlaywright()
        self.browser = MockBrowser()
        self.context = MockContext()

    async def start_playwright(self):
        return self.playwright

    async def launch_browser(self, *args, **kwargs):
        return self.browser

    async def create_context(self, *args, **kwargs):
        return self.context

    async def create_page(self, *args, **kwargs):
        return MockPage()

    async def close_page(self, page):
        if page:
            await page.close()

    async def close_context(self, context):
        if context:
            await context.close()

    async def close_browser(self, browser):
        if browser:
            await browser.close()

    async def stop_playwright(self, playwright):
        if playwright:
            await playwright.stop()

    async def execute_action(self, page, args):
        pass


# ==========================================
# 1. Tool Registry & Permission Integration
# ==========================================


@pytest.fixture
def fake_browser_for_the_route():
    """Give the REST route a browser built on this file's mock instead of the real one.

    `mj.api.routes.web._browser_service` is constructed at import with the real Playwright provider,
    so the guard that keeps the suite from opening real windows would otherwise refuse every request
    this file's API tests make. Reached through the same injection the service supports normally.
    """
    provider = MockIntegrationBrowserProvider()
    service = BrowserService(provider=provider, session_manager=BrowserSessionManager(provider=provider))
    with patch("mj.api.routes.web._browser_service", service):
        yield


def test_browser_session_tool_registered_in_default_registry():
    """BrowserSessionTool is registered in default tool registry."""
    registry = get_default_tool_registry()
    assert registry.has("browser.session")
    tool = registry.get("browser.session")
    assert tool is not None
    assert isinstance(tool, BrowserSessionTool)
    assert tool.risk_level == RiskLevel.LOW


@pytest.mark.asyncio
async def test_browser_session_tool_execution_flow():
    """ToolRegistry -> BrowserSessionTool -> BrowserSessionManager -> Verification -> Result."""
    provider = MockIntegrationBrowserProvider()
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)
    tool = BrowserSessionTool(service=service)

    ctx = ExecutionContext(
        request_id="req_integ_browser",
        session_id="integ_session_1",
    )

    # 1. Start Session
    start_result = await tool.execute(
        context=ctx,
        arguments={"action": "start", "session_id": "integ_session_1"},
    )
    assert start_result["status"] == "COMPLETED"
    assert start_result["verified"] is True
    assert start_result["snapshot"]["state"] == BrowserSessionState.READY.value
    assert start_result["snapshot"]["tabs_count"] == 1

    # 2. Health check
    health_result = await tool.execute(
        context=ctx,
        arguments={"action": "health", "session_id": "integ_session_1"},
    )
    assert health_result["status"] == "COMPLETED"
    assert health_result["verified"] is True
    assert health_result["health"]["status"] == "HEALTHY"

    # 3. New tab
    tab_result = await tool.execute(
        context=ctx,
        arguments={"action": "new_tab", "session_id": "integ_session_1"},
    )
    assert tab_result["status"] == "COMPLETED"
    assert "tab" in tab_result

    # 4. List tabs
    tabs_result = await tool.execute(
        context=ctx,
        arguments={"action": "list_tabs", "session_id": "integ_session_1"},
    )
    assert tabs_result["status"] == "COMPLETED"
    assert tabs_result["tabs_count"] == 2

    # 5. Close session
    close_result = await tool.execute(
        context=ctx,
        arguments={"action": "close", "session_id": "integ_session_1"},
    )
    assert close_result["status"] == "COMPLETED"
    assert close_result["verified"] is True


# ==========================================
# 2. REST API Integration Endpoints
# ==========================================


def test_rest_api_browser_status(client: TestClient):
    """GET /web/browser/status returns engine and active session info."""
    response = client.get("/web/browser/status")
    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "playwright"
    assert data["status"] == "ready"


def test_rest_api_browser_session_lifecycle(client: TestClient, fake_browser_for_the_route: None):
    """POST /web/browser/session and GET /web/browser/session/{id} manage session via API.

    The route holds its own BrowserService built on the real provider, which now refuses to start a
    session while APP_ENV=test - that is the guard that stopped the suite from opening real Chrome
    windows. This test is about the API's shape, so it gets the mock provider this file already has.
    """
    # 1. Start or get session (mocked in background or fast run)
    response = client.post(
        "/web/browser/session",
        json={"action": "start", "session_id": "api_test_sess", "headless": True},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "COMPLETED"
    assert data["session_id"] == "api_test_sess"

    # 2. Query session health
    health_resp = client.get("/web/browser/session/api_test_sess/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["session_id"] == "api_test_sess"

    # 3. Delete / close session
    close_resp = client.delete("/web/browser/session/api_test_sess")
    assert close_resp.status_code == 200
    assert close_resp.json()["status"] == "CLOSED"
