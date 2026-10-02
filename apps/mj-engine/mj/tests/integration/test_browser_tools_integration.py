"""Integration tests for Phase 2.17 Browser Tools (Tool Registry, REST API, Multi-Step Flows)."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from mj.execution.models import ExecutionContext
from mj.tests.unit.test_browser_tools import MockUnitBrowserProvider
from mj.tools.registry import ToolRegistry
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager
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


@pytest.fixture
def integration_service():
    provider = MockUnitBrowserProvider()
    session_manager = BrowserSessionManager(provider=provider)
    service = BrowserService(provider=provider, session_manager=session_manager)
    return service, session_manager, provider


@pytest.fixture
def custom_registry(integration_service):
    service, _, _ = integration_service
    reg = ToolRegistry()
    reg.register(BrowserOpenTool(service=service))
    reg.register(BrowserNavigateTool(service=service))
    reg.register(BrowserSearchTool(service=service))
    reg.register(BrowserTypeTool(service=service))
    reg.register(BrowserClickTool(service=service))
    reg.register(BrowserScrollTool(service=service))
    reg.register(BrowserBackTool(service=service))
    reg.register(BrowserForwardTool(service=service))
    reg.register(BrowserCloseTabTool(service=service))
    return reg


# ==========================================
# 1. Tool Registry Dispatch Tests
# ==========================================


@pytest.mark.asyncio
async def test_tool_registry_browser_open(custom_registry):
    tool = custom_registry.get("browser.open")
    assert tool is not None
    ctx = ExecutionContext(request_id="r1", session_id="s1")

    res = await tool.execute(ctx, {"url": "https://example.com"})
    assert res["status"] == "COMPLETED"
    assert res["verified"] is True


@pytest.mark.asyncio
async def test_tool_registry_browser_search(custom_registry):
    tool = custom_registry.get("browser.search")
    assert tool is not None
    ctx = ExecutionContext(request_id="r2", session_id="s2")

    res = await tool.execute(ctx, {"query": "python playwright async", "engine": "duckduckgo"})
    assert res["status"] == "COMPLETED"
    assert "duckduckgo.com" in res["url"]


@pytest.mark.asyncio
async def test_tool_registry_browser_scroll_and_history(custom_registry):
    scroll_tool = custom_registry.get("browser.scroll")
    back_tool = custom_registry.get("browser.back")
    ctx = ExecutionContext(request_id="r3", session_id="s3")

    scroll_res = await scroll_tool.execute(ctx, {"direction": "down", "pixels": 300})
    assert scroll_res["status"] == "COMPLETED"

    back_res = await back_tool.execute(ctx, {})
    assert back_res["status"] == "COMPLETED"


# ==========================================
# 2. Multi-Step Sequential Workflow Test
# ==========================================


@pytest.mark.asyncio
async def test_multi_step_browser_workflow(custom_registry):
    """End-to-end multi-step workflow: Open -> Search -> Type -> Click -> Scroll -> History -> Close Tab."""
    ctx = ExecutionContext(request_id="multi_1", session_id="sess_flow")

    open_tool = custom_registry.get("browser.open")
    search_tool = custom_registry.get("browser.search")
    type_tool = custom_registry.get("browser.type")
    click_tool = custom_registry.get("browser.click")
    scroll_tool = custom_registry.get("browser.scroll")
    back_tool = custom_registry.get("browser.back")
    close_tab_tool = custom_registry.get("browser.close_tab")

    # Step 1: Open
    r1 = await open_tool.execute(ctx, {"session_id": "flow_1"})
    assert r1["status"] == "COMPLETED"

    # Step 2: Search
    r2 = await search_tool.execute(ctx, {"query": "latest news", "session_id": "flow_1"})
    assert r2["status"] == "COMPLETED"

    # Step 3: Type
    r3 = await type_tool.execute(ctx, {"selector": "input.search", "value": "updated term", "session_id": "flow_1"})
    assert r3["status"] == "COMPLETED"

    # Step 4: Click
    r4 = await click_tool.execute(ctx, {"selector": "button.submit", "session_id": "flow_1"})
    assert r4["status"] == "COMPLETED"

    # Step 5: Scroll
    r5 = await scroll_tool.execute(ctx, {"direction": "down", "pixels": 500, "session_id": "flow_1"})
    assert r5["status"] == "COMPLETED"

    # Step 6: Back
    r6 = await back_tool.execute(ctx, {"session_id": "flow_1"})
    assert r6["status"] == "COMPLETED"

    # Step 7: Close Tab
    r7 = await close_tab_tool.execute(ctx, {"session_id": "flow_1"})
    assert r7["status"] == "COMPLETED"


# ==========================================
# 3. REST API Endpoint Tests
# ==========================================


def test_rest_api_browser_status(client: TestClient):
    response = client.get("/web/browser/status")
    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "playwright"
    assert data["browser"] == "chromium"


@pytest.fixture
def fake_browser_for_the_route():
    """Hand the REST route a browser built on this file's mock rather than the real one.

    `mj.api.routes.web._browser_service` is built at import with the real Playwright provider, so the
    guard that keeps the suite off the developer's desktop would refuse every request here. Injected
    the same way the service supports normally.
    """
    provider = MockUnitBrowserProvider()
    service = BrowserService(provider=provider, session_manager=BrowserSessionManager(provider=provider))
    with patch("mj.api.routes.web._browser_service", service):
        yield


def test_rest_api_browser_action_open(client: TestClient, fake_browser_for_the_route: None):
    """The REST route holds its own BrowserService on the real provider, which refuses to launch
    anything while APP_ENV=test - the guard that stopped the suite opening real Chrome windows. This
    test is about the API's response shape, so it gets a mock browser like the rest of this file."""
    payload = {
        "action": "open",
        "session_id": "api_test_sess",
    }
    response = client.post("/web/browser/open", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "COMPLETED"
    assert data["verified"] is True


def test_default_tool_registry_has_no_browser_execute():
    """Verify production default ToolRegistry does not contain browser.execute."""
    from mj.tools.registry import get_default_tool_registry
    registry = get_default_tool_registry()
    assert registry.get("browser.execute") is None
    assert not registry.has("browser.execute")
