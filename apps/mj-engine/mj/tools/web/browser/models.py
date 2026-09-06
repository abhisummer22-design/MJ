"""Data models and schemas for Browser Session Manager and Browser Automation (Phase 2.16)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from mj.domain.common import utc_now

# ==========================================
# 1. Browser Session & Lifecycle Enums
# ==========================================


class BrowserSessionState(str, Enum):
    """Normalized lifecycle states for browser sessions (Phase 2.16)."""

    CREATED = "CREATED"
    STARTING = "STARTING"
    READY = "READY"
    RUNNING = "RUNNING"
    DEGRADED = "DEGRADED"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    FAILED = "FAILED"


# ==========================================
# 2. Browser Tab & Session Models
# ==========================================


class BrowserTabInfo(BaseModel):
    """Structured representation of a single browser tab / page."""

    tab_id: str = Field(..., description="Unique stable identifier for the tab")
    url: str = Field(default="about:blank", description="Current URL of the tab")
    title: str = Field(default="", description="Document title of the tab")
    is_active: bool = Field(default=False, description="Whether this is the currently active/focused tab")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp when tab was opened")


class BrowserSessionSnapshot(BaseModel):
    """Serializable snapshot of a managed browser session state."""

    session_id: str = Field(..., description="Unique session identifier")
    browser_type: str = Field(default="chromium", description="Browser engine (e.g. chromium, msedge)")
    state: BrowserSessionState = Field(default=BrowserSessionState.CREATED, description="Current session lifecycle state")
    active_tab_id: str | None = Field(default=None, description="Identifier of currently active tab")
    current_url: str | None = Field(default=None, description="URL of active page")
    tabs: list[BrowserTabInfo] = Field(default_factory=list, description="List of open tabs")
    tabs_count: int = Field(default=0, description="Total number of active tabs")
    headless: bool = Field(default=True, description="Whether browser is running in headless mode")
    persistent: bool = Field(default=False, description="Whether session uses persistent context/profile")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of session creation")
    last_activity: datetime = Field(default_factory=utc_now, description="Timestamp of most recent activity")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary session metadata")


class BrowserHealthData(BaseModel):
    """Structured health check report for a browser session."""

    session_id: str = Field(..., description="Session identifier")
    state: str = Field(..., description="Session state name")
    is_connected: bool = Field(..., description="Whether Playwright browser process is connected")
    has_context: bool = Field(..., description="Whether browser context is active and usable")
    has_active_page: bool = Field(..., description="Whether active page exists and is not closed")
    tabs_count: int = Field(default=0, description="Number of alive tabs")
    status: str = Field(default="HEALTHY", description="Health evaluation: HEALTHY, DEGRADED, FAILED, CLOSED")
    details: dict[str, Any] = Field(default_factory=dict, description="Detailed diagnostic metrics")


class BrowserSessionArgs(BaseModel):
    """Input arguments for controlled browser session operations."""

    action: str = Field(
        default="get_or_start",
        description="Session operation: 'start', 'get_or_start', 'close', 'health', 'snapshot', 'new_tab', 'close_tab', 'switch_tab', 'list_tabs'",
    )
    session_id: str = Field(default="default", description="Target session identifier")
    headless: bool | None = Field(default=None, description="Override headless execution mode")
    tab_id: str | None = Field(default=None, description="Target tab ID for tab operations")
    url: str | None = Field(default=None, description="Optional initial URL for new tab creation")

    @model_validator(mode="before")
    @classmethod
    def normalize_action_alias(cls, data: Any) -> Any:
        # Verified live: Gemini Live sends 'command' for this exact key, silently dropped by
        # Pydantic's default extra="ignore" - the session then ran with the "action" field's
        # default (get_or_start) instead of what was actually asked for, with no error at all.
        if isinstance(data, dict) and not data.get("action"):
            for alias in ("command", "operation"):
                if data.get(alias):
                    data["action"] = data[alias]
                    break
        return data


# ==========================================
# 3. Browser Action Models (Phase 2.17)
# ==========================================


class BrowserAction(str, Enum):
    """Supported browser operations for Phase 2.17."""

    OPEN = "open"
    OPEN_URL = "open_url"
    NAVIGATE = "navigate"
    SEARCH = "search"
    TYPE = "type"
    FILL = "fill"
    CLICK = "click"
    SCROLL = "scroll"
    BACK = "back"
    GO_BACK = "go_back"
    FORWARD = "forward"
    GO_FORWARD = "go_forward"
    CLOSE_TAB = "close_tab"
    CLOSE = "close"
    RELOAD = "reload"
    INSPECT_PAGE = "inspect_page"
    EXTRACT_TEXT = "extract_text"
    FIND_ELEMENT = "find_element"
    SELECT_OPTION = "select_option"
    SCREENSHOT = "screenshot"


class BrowserScrollDirection(str, Enum):
    """Supported scrolling directions."""

    UP = "up"
    DOWN = "down"


class BrowserActionArgs(BaseModel):
    """Input arguments for controlled browser actions."""

    action: BrowserAction = Field(default=BrowserAction.OPEN, description="Browser action to perform")
    url: str | None = Field(default=None, description="Target webpage URL to navigate to")
    query: str | None = Field(default=None, description="Search query string for browser.search")
    engine: str | None = Field(default=None, description="Target search engine: google, duckduckgo, bing, youtube")
    selector: str | None = Field(default=None, description="CSS or element selector")
    text: str | None = Field(default=None, description="Semantic text, label, placeholder, or content to locate")
    value: str | None = Field(default=None, description="Text value to enter or type into field")
    direction: str = Field(default="down", description="Scroll direction: 'up' or 'down'")
    pixels: int = Field(default=500, description="Pixel distance to scroll (50 - 5000)")
    tab_id: str | None = Field(default=None, description="Target tab ID for tab closure/operations")
    screenshot_path: str | None = Field(default=None, description="Custom file path to save screenshot PNG")
    full_page: bool = Field(default=False, description="Whether screenshot captures entire scrollable page")
    max_length: int = Field(default=15000, ge=100, le=50000, description="Max character length for extracted text")
    timeout_ms: int = Field(default=15000, ge=1000, le=60000, description="Operation timeout in milliseconds")
    session_id: str = Field(default="default", description="Browser session ID to target")

    @field_validator("url")
    @classmethod
    def clean_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        clean = v.strip()
        if not clean:
            return None
        # Prepend https:// if user provided plain domain (e.g. "example.com")
        if ":" not in clean and not clean.startswith("//"):
            clean = f"https://{clean}"
        return clean


class BrowserPageInfo(BaseModel):
    """Metadata summary of the currently loaded webpage."""

    url: str = Field(..., description="Current browser URL")
    title: str = Field(..., description="Current document title")
    status_code: int | None = Field(default=None, description="HTTP response status code")
    content_length: int = Field(default=0, description="Approximate visible character length")
    headings: list[str] = Field(default_factory=list, description="Top page headings (H1, H2)")
    meta_description: str | None = Field(default=None, description="HTML meta description if present")


class BrowserElementInfo(BaseModel):
    """Metadata of an element found on the webpage."""

    selector: str = Field(..., description="Element selector")
    tag_name: str = Field(..., description="HTML tag name")
    text: str = Field(default="", description="Visible text inside element")
    is_visible: bool = Field(default=True, description="Whether element is visible in viewport")
    attributes: dict[str, str] = Field(default_factory=dict, description="Key element attributes (id, name, type, href)")


class BrowserActionResultData(BaseModel):
    """Normalized result payload for browser actions."""

    action: str = Field(..., description="Action that was executed")
    url: str | None = Field(default=None, description="Active page URL")
    title: str | None = Field(default=None, description="Active page title")
    extracted_text: str | None = Field(default=None, description="Extracted visible text if applicable")
    screenshot_path: str | None = Field(default=None, description="Saved screenshot path if applicable")
    elements_found: int | None = Field(default=None, description="Count of elements matched if querying")
    page_info: BrowserPageInfo | None = Field(default=None, description="Detailed page metadata")
    session_snapshot: BrowserSessionSnapshot | None = Field(default=None, description="Browser session snapshot")
    status: str = Field(default="COMPLETED", description="Execution status: COMPLETED, FAILED")
    verified: bool = Field(default=True, description="Whether action outcome was verified")
    evidence: str | None = Field(default=None, description="Verification evidence description")
    execution_time_ms: float = Field(default=0.0, description="Execution duration in milliseconds")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of execution")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary metadata")
