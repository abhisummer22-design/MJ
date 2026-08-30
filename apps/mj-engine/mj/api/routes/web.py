"""REST API routes for Web Search and Browser Automation capabilities (Phase 2.16)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from mj.execution.models import ExecutionContext
from mj.security.auth import require_auth
from mj.tools.web.browser.errors import (
    BrowserError,
    BrowserSecurityError,
    BrowserSessionNotFoundError,
)
from mj.tools.web.browser.goal_planner import BrowserGoalPlanner
from mj.tools.web.browser.grounding_engine import VisualGroundingEngine
from mj.tools.web.browser.grounding_models import (
    BrowserObservation,
    GroundingRequest,
    GroundingResult,
)
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
    BrowserHealthData,
    BrowserSessionArgs,
    BrowserSessionSnapshot,
    BrowserTabInfo,
)
from mj.tools.web.browser.planner_models import BrowserPlan
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import get_default_browser_session_manager
from mj.tools.web.search.errors import (
    WebSearchError,
    WebSearchInvalidQueryError,
    WebSearchRateLimitError,
    WebSearchSSRFBlockedError,
    WebSearchTimeoutError,
)
from mj.tools.web.search.models import (
    WebSearchArgs,
    WebSearchResultData,
)
from mj.tools.web.search.service import WebSearchService

router = APIRouter(prefix="/web", tags=["Web & Browser Automation"])

_search_service = WebSearchService()
_browser_service = BrowserService()
_grounding_engine = VisualGroundingEngine()
_goal_planner = BrowserGoalPlanner(service=_browser_service)


# ==========================================
# 1. Web Search Endpoints
# ==========================================


@router.post(
    "/search",
    response_model=WebSearchResultData,
    summary="Execute live web search query with SSRF safety and ranking",
    dependencies=[Depends(require_auth)],
)
async def search_web(payload: WebSearchArgs) -> WebSearchResultData:
    """Execute live web search query and return ranked, structured results."""
    try:
        return await _search_service.search(
            query=payload.query,
            max_results=payload.max_results,
            safe_search=payload.safe_search,
            domain_restriction=payload.domain_restriction,
        )
    except WebSearchInvalidQueryError as err:
        raise HTTPException(status_code=400, detail=err.message) from err
    except WebSearchSSRFBlockedError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except WebSearchRateLimitError as err:
        raise HTTPException(status_code=429, detail=err.message) from err
    except WebSearchTimeoutError as err:
        raise HTTPException(status_code=504, detail=err.message) from err
    except WebSearchError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected web search error: {err}") from err


# ==========================================
# 2. Browser Session Endpoints (Phase 2.16)
# ==========================================


@router.post(
    "/browser/session",
    response_model=dict[str, Any],
    summary="Start or retrieve a managed browser session",
    dependencies=[Depends(require_auth)],
)
async def manage_browser_session(payload: BrowserSessionArgs) -> dict[str, Any]:
    """Start, retrieve, or manage browser session lifecycle."""
    try:
        return await _browser_service.manage_session(payload)
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected session error: {err}") from err


@router.get(
    "/browser/session/{session_id}",
    response_model=BrowserSessionSnapshot,
    summary="Get current state snapshot of a browser session",
    dependencies=[Depends(require_auth)],
)
async def get_session_snapshot(session_id: str) -> BrowserSessionSnapshot:
    """Retrieve structured snapshot of the requested browser session."""
    manager = get_default_browser_session_manager()
    try:
        return await manager.get_snapshot(session_id=session_id)
    except BrowserSessionNotFoundError as err:
        raise HTTPException(status_code=404, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=str(err)) from err


@router.get(
    "/browser/session/{session_id}/health",
    response_model=BrowserHealthData,
    summary="Get health check report of a browser session",
    dependencies=[Depends(require_auth)],
)
async def get_session_health(session_id: str) -> BrowserHealthData:
    """Run live health check on the requested browser session."""
    manager = get_default_browser_session_manager()
    return await manager.get_health(session_id=session_id)


@router.delete(
    "/browser/session/{session_id}",
    summary="Close and terminate a browser session",
    dependencies=[Depends(require_auth)],
)
async def close_browser_session(session_id: str) -> dict[str, Any]:
    """Gracefully close and cleanup browser session."""
    manager = get_default_browser_session_manager()
    closed = await manager.close_session(session_id=session_id)
    return {"session_id": session_id, "closed": closed, "status": "CLOSED"}


@router.get(
    "/browser/session/{session_id}/tabs",
    response_model=list[BrowserTabInfo],
    summary="List all open tabs in a browser session",
    dependencies=[Depends(require_auth)],
)
async def list_session_tabs(session_id: str) -> list[BrowserTabInfo]:
    """List open tabs within the session."""
    manager = get_default_browser_session_manager()
    try:
        return await manager.list_tabs(session_id=session_id)
    except BrowserSessionNotFoundError as err:
        raise HTTPException(status_code=404, detail=err.message) from err


@router.post(
    "/browser/session/{session_id}/tabs",
    response_model=BrowserTabInfo,
    summary="Open a new tab in a browser session",
    dependencies=[Depends(require_auth)],
)
async def new_session_tab(session_id: str, url: str | None = Query(default=None)) -> BrowserTabInfo:
    """Open a new tab in the active browser session."""
    manager = get_default_browser_session_manager()
    try:
        return await manager.new_tab(session_id=session_id, url=url)
    except Exception as err:
        raise HTTPException(status_code=500, detail=str(err)) from err


# ==========================================
# 3. Browser Action & Status Endpoints
# ==========================================


@router.post(
    "/browser/action",
    response_model=BrowserActionResultData,
    summary="Execute controlled browser action (navigate, search, type, click, scroll, back, forward, screenshot)",
    dependencies=[Depends(require_auth)],
)
async def execute_browser_action(payload: BrowserActionArgs) -> BrowserActionResultData:
    """Execute structured browser automation action."""
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Unexpected browser action error: {err}") from err


@router.post(
    "/browser/open",
    response_model=BrowserActionResultData,
    summary="Open or reuse browser session",
    dependencies=[Depends(require_auth)],
)
async def open_browser(payload: BrowserActionArgs) -> BrowserActionResultData:
    payload.action = BrowserAction.OPEN
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.post(
    "/browser/navigate",
    response_model=BrowserActionResultData,
    summary="Navigate browser page to URL",
    dependencies=[Depends(require_auth)],
)
async def navigate_browser(payload: BrowserActionArgs) -> BrowserActionResultData:
    payload.action = BrowserAction.NAVIGATE
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.post(
    "/browser/search",
    response_model=BrowserActionResultData,
    summary="Perform search in browser UI",
    dependencies=[Depends(require_auth)],
)
async def search_browser(payload: BrowserActionArgs) -> BrowserActionResultData:
    payload.action = BrowserAction.SEARCH
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.post(
    "/browser/click",
    response_model=BrowserActionResultData,
    summary="Click element on browser page",
    dependencies=[Depends(require_auth)],
)
async def click_browser(payload: BrowserActionArgs) -> BrowserActionResultData:
    payload.action = BrowserAction.CLICK
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.post(
    "/browser/scroll",
    response_model=BrowserActionResultData,
    summary="Scroll browser page",
    dependencies=[Depends(require_auth)],
)
async def scroll_browser(payload: BrowserActionArgs) -> BrowserActionResultData:
    payload.action = BrowserAction.SCROLL
    try:
        return await _browser_service.execute_action(payload)
    except BrowserSecurityError as err:
        raise HTTPException(status_code=403, detail=err.message) from err
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.get(
    "/browser/status",
    summary="Check browser engine status and active session info",
    dependencies=[Depends(require_auth)],
)
async def get_browser_status() -> dict[str, Any]:
    """Retrieve browser engine status."""
    manager = get_default_browser_session_manager()
    sessions = await manager.list_sessions()
    return {
        "engine": "playwright",
        "browser": "chromium",
        "status": "ready",
        "active_sessions_count": len(sessions),
        "sessions": [s.model_dump(mode="json") for s in sessions],
    }


# ==========================================
# 4. Visual Grounding & Agentic Planning (Phase 2.18)
# ==========================================


@router.post(
    "/browser/ground",
    response_model=GroundingResult,
    summary="Ground natural language query to candidate UI elements",
    dependencies=[Depends(require_auth)],
)
async def ground_browser_element(payload: GroundingRequest) -> GroundingResult:
    """Ground target element using DOM and visual perception."""
    try:
        manager = get_default_browser_session_manager()
        page = await manager.get_current_page(session_id=payload.session_id)
        return await _grounding_engine.ground(payload, page)
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.get(
    "/browser/observe",
    response_model=BrowserObservation,
    summary="Capture DOM and visual observation snapshot of active page",
    dependencies=[Depends(require_auth)],
)
async def observe_browser_page(
    session_id: str = Query("default", description="Browser session ID to observe"),
) -> BrowserObservation:
    """Capture perception snapshot."""
    try:
        manager = get_default_browser_session_manager()
        page = await manager.get_current_page(session_id=session_id)
        return await _grounding_engine.observe(page, session_id=session_id)
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err


@router.post(
    "/browser/plan",
    response_model=BrowserPlan,
    summary="Create and optionally execute multi-step browser goal plan",
    dependencies=[Depends(require_auth)],
)
async def plan_browser_goal(
    goal: str = Query(..., description="High-level user goal"),
    session_id: str = Query("default", description="Target browser session ID"),
    execute: bool = Query(False, description="Whether to execute plan immediately"),
) -> BrowserPlan:
    """Create or execute browser goal plan."""
    try:
        plan = _goal_planner.create_plan(goal=goal, session_id=session_id)
        if execute:
            ctx = ExecutionContext(request_id="api_plan_req", session_id=session_id)
            return await _goal_planner.execute_plan(plan, ctx)
        return plan
    except BrowserError as err:
        raise HTTPException(status_code=500, detail=err.message) from err
