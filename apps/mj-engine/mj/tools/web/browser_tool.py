"""Browser Automation and Browser Action Tools (Phase 2.17).

Provides structured, permission-evaluated, verifiable tools built on top of BrowserSessionManager.
Browser tools NEVER directly own or instantiate Playwright lifecycle.
"""

from typing import Any

from pydantic import BaseModel, Field, model_validator

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserSessionArgs,
)
from mj.tools.web.browser.service import BrowserService

# ==========================================
# 1. Core Action Schemas (Phase 2.17)
# ==========================================


class OpenArgs(BaseModel):
    """Arguments for browser.open tool."""

    url: str | None = Field(default=None, description="Optional target webpage URL to open")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Operation timeout in milliseconds")


class NavigateArgs(BaseModel):
    """Arguments for browser.navigate tool."""

    url: str = Field(..., min_length=1, description="Target webpage URL (must be http or https)")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Navigation timeout in milliseconds")


class BrowserSearchArgs(BaseModel):
    """Arguments for browser.search tool."""

    query: str = Field(..., min_length=1, description="Search query string to search on the browser")
    engine: str = Field(default="google", description="Search engine: 'google', 'duckduckgo', 'bing', 'youtube'")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Search timeout in milliseconds")

    @model_validator(mode="before")
    @classmethod
    def normalize_engine_alias(cls, data: Any) -> Any:
        # Verified live: Gemini Live sends 'search_engine' for this exact key, silently
        # dropped by extra="ignore" - the search then always ran on the default engine
        # regardless of which one was actually requested.
        if isinstance(data, dict) and not data.get("engine"):
            for alias in ("search_engine", "browser_engine", "provider"):
                if data.get(alias):
                    data["engine"] = data[alias]
                    break
        return data


class TypeArgs(BaseModel):
    """Arguments for browser.type tool."""

    text: str | None = Field(default=None, description="Semantic field identifier, label, or placeholder to target")
    value: str | None = Field(default=None, description="Text value to enter into the field")
    selector: str | None = Field(default=None, description="Optional CSS/XPath selector")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Type timeout in milliseconds")


class ClickArgs(BaseModel):
    """Arguments for browser.click tool."""

    selector: str | None = Field(default=None, description="CSS or element selector to click")
    text: str | None = Field(default=None, description="Visible button text, link text, or label to click")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Click timeout in milliseconds")


class ScrollArgs(BaseModel):
    """Arguments for browser.scroll tool."""

    direction: str = Field(default="down", description="Scroll direction: 'up' or 'down'")
    pixels: int = Field(default=500, description="Pixel distance to scroll (50 - 5000)")
    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Operation timeout in milliseconds")

    @model_validator(mode="before")
    @classmethod
    def normalize_pixels_alias(cls, data: Any) -> Any:
        # Verified live: Gemini Live sends 'amount' for this exact key, silently dropped by
        # extra="ignore" - the scroll distance then silently fell back to the 500px default
        # regardless of what distance was actually requested.
        if isinstance(data, dict) and "pixels" not in data:
            for alias in ("amount", "distance", "scroll_amount"):
                if data.get(alias) is not None:
                    data["pixels"] = data[alias]
                    break
        return data


class HistoryArgs(BaseModel):
    """Arguments for browser.back and browser.forward tools."""

    session_id: str = Field(default="default", description="Target browser session identifier")
    timeout_ms: int = Field(default=15000, description="Navigation timeout in milliseconds")


class CloseTabArgs(BaseModel):
    """Arguments for browser.close_tab tool."""

    tab_id: str | None = Field(default=None, description="ID of the tab to close (default: active tab)")
    session_id: str = Field(default="default", description="Target browser session identifier")


# ==========================================
# 2. Dedicated Browser Tools (Phase 2.17)
# ==========================================


class BrowserOpenTool(BaseTool):
    """Tool to start or reuse a browser session and optionally load a URL."""

    name: str = "browser.open"
    description: str = "Start or reuse a browser session, optionally loading an initial webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[OpenArgs] = OpenArgs
    default_timeout_seconds: float = 30.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = OpenArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.OPEN,
            url=args.url,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserNavigateTool(BaseTool):
    """Tool to navigate the active browser page to a specific URL."""

    name: str = "browser.navigate"
    description: str = "Navigate the active browser page to a specified http/https URL."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[NavigateArgs] = NavigateArgs
    default_timeout_seconds: float = 25.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = NavigateArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.NAVIGATE,
            url=args.url,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserSearchTool(BaseTool):
    """Tool to perform a search query directly in the browser UI."""

    name: str = "browser.search"
    description: str = (
        "Open the visible browser and perform an on-page search using a specific search engine "
        "(Google, YouTube, DuckDuckGo, Bing). Use only when the user explicitly wants the browser "
        "opened or wants to keep browsing after the search - for a quick text answer use web.search instead."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[BrowserSearchArgs] = BrowserSearchArgs
    default_timeout_seconds: float = 25.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = BrowserSearchArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.SEARCH,
            query=args.query,
            engine=args.engine,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserTypeTool(BaseTool):
    """Tool to type text into an input field using selectors or semantic locators."""

    name: str = "browser.type"
    description: str = "Type text into an input field or text area on the active webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[TypeArgs] = TypeArgs
    default_timeout_seconds: float = 20.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = TypeArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.TYPE,
            text=args.text,
            value=args.value,
            selector=args.selector,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserClickTool(BaseTool):
    """Tool to click a button, link, or element on the active webpage."""

    name: str = "browser.click"
    description: str = "Click a button, link, or clickable element on the active browser webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[ClickArgs] = ClickArgs
    default_timeout_seconds: float = 20.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = ClickArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.CLICK,
            selector=args.selector,
            text=args.text,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserScrollTool(BaseTool):
    """Tool to scroll the active browser page up or down."""

    name: str = "browser.scroll"
    description: str = "Scroll the active webpage up or down by a specified pixel amount."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[ScrollArgs] = ScrollArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = ScrollArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.SCROLL,
            direction=args.direction,
            pixels=args.pixels,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserBackTool(BaseTool):
    """Tool to navigate back in browser history."""

    name: str = "browser.back"
    description: str = "Navigate back in browser page history."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[HistoryArgs] = HistoryArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = HistoryArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.BACK,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserForwardTool(BaseTool):
    """Tool to navigate forward in browser history."""

    name: str = "browser.forward"
    description: str = "Navigate forward in browser page history."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[HistoryArgs] = HistoryArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = HistoryArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.FORWARD,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserCloseTabTool(BaseTool):
    """Tool to close a specific or the active browser tab."""

    name: str = "browser.close_tab"
    description: str = "Close a specific browser tab or the currently active tab."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[CloseTabArgs] = CloseTabArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = CloseTabArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.CLOSE_TAB,
            tab_id=args.tab_id,
            session_id=args.session_id,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


# ==========================================
# 3. Supplementary & Compatibility Tools
# ==========================================


class BrowserSessionTool(BaseTool):
    """Tool allowing the agent to manage browser lifecycle, context, tabs, and health states."""

    name: str = "browser.session"
    description: str = (
        "Manage browser session lifecycles (start, get_or_start, health, snapshot, "
        "new_tab, close_tab, switch_tab, list_tabs, close)."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[BrowserSessionArgs] = BrowserSessionArgs
    default_timeout_seconds: float = 35.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = BrowserSessionArgs.model_validate(arguments)
        return await self.service.manage_session(args, dry_run=dry_run)


class BrowserTool(BaseTool):
    """Generic tool allowing the agent to perform controlled browser operations on active session."""

    name: str = "browser.execute"
    description: str = (
        "Perform browser operations including open, navigate, search, type, click, scroll, "
        "back, forward, extract_text, inspect_page, and screenshot on active session."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[BrowserActionArgs] = BrowserActionArgs
    default_timeout_seconds: float = 30.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = BrowserActionArgs.model_validate(arguments)
        result = await self.service.execute_action(args, dry_run=dry_run)
        return result.model_dump(mode="json")


class BrowserOpenUrlTool(BaseTool):
    """Compatibility tool for opening a webpage in the browser."""

    name: str = "browser.open_url"
    description: str = "Open and load a webpage in the browser."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[NavigateArgs] = NavigateArgs
    default_timeout_seconds: float = 20.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = NavigateArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.NAVIGATE,
            url=args.url,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class ReadPageArgs(BaseModel):
    session_id: str = Field(default="default", description="Browser session ID to read from")
    selector: str | None = Field(default=None, description="Optional CSS selector to extract text from")
    max_length: int = Field(default=15000, description="Max character count for extracted content")


class BrowserReadPageTool(BaseTool):
    """Tool specifically for reading visible text from the current webpage."""

    name: str = "browser.read_page"
    description: str = "Extract and read visible text content from the active webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.READ_ONLY
    args_schema: type[ReadPageArgs] = ReadPageArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = ReadPageArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.EXTRACT_TEXT,
            session_id=args.session_id,
            selector=args.selector,
            max_length=args.max_length,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class ScreenshotArgs(BaseModel):
    session_id: str = Field(default="default", description="Browser session ID to screenshot")
    screenshot_path: str | None = Field(default=None, description="Optional file path destination")
    full_page: bool = Field(default=False, description="Whether to capture full page height")


class BrowserScreenshotTool(BaseTool):
    """Tool specifically for capturing webpage screenshots."""

    name: str = "browser.screenshot"
    description: str = "Capture a screenshot of the active browser webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[ScreenshotArgs] = ScreenshotArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = ScreenshotArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.SCREENSHOT,
            session_id=args.session_id,
            screenshot_path=args.screenshot_path,
            full_page=args.full_page,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")


class FillArgs(BaseModel):
    selector: str = Field(..., description="Input element selector to type into")
    value: str = Field(..., description="Text value to enter into the field")
    session_id: str = Field(default="default", description="Browser session ID")
    timeout_ms: int = Field(default=15000, description="Fill timeout in milliseconds")


class BrowserFillTool(BaseTool):
    """Compatibility tool for filling text into an input field on the webpage."""

    name: str = "browser.fill"
    description: str = "Fill text into an input field or form on the active webpage."
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.REVERSIBLE_SIDE_EFFECT
    args_schema: type[FillArgs] = FillArgs
    default_timeout_seconds: float = 15.0

    def __init__(self, service: BrowserService | None = None) -> None:
        self.service = service or BrowserService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        args = FillArgs.model_validate(arguments)
        action_args = BrowserActionArgs(
            action=BrowserAction.FILL,
            selector=args.selector,
            value=args.value,
            session_id=args.session_id,
            timeout_ms=args.timeout_ms,
        )
        result = await self.service.execute_action(action_args, dry_run=dry_run)
        return result.model_dump(mode="json")
