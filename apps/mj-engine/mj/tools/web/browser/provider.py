"""Browser automation provider interface and real Playwright provider (Phase 2.16)."""

import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any

from mj.core.logging import get_logger
from mj.tools.web.browser.errors import (
    BrowserActionTimeoutError,
    BrowserClickFailedError,
    BrowserContextError,
    BrowserElementNotFoundError,
    BrowserHistoryFailedError,
    BrowserNavigationError,
    BrowserScrollFailedError,
    BrowserSecurityError,
    BrowserStartError,
    BrowserTypeFailedError,
    BrowserUnavailableError,
)
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
    BrowserPageInfo,
)
from mj.tools.web.browser.security import (
    get_safe_screenshot_path,
    sanitize_extracted_text,
    validate_browser_url,
)

logger = get_logger("mj.tools.web.browser.provider")


class BaseBrowserProvider(ABC):
    """Abstract contract for browser automation providers."""

    name: str = "base"

    @abstractmethod
    async def start_playwright(self) -> Any:
        """Start Playwright runtime instance."""

    @abstractmethod
    async def launch_browser(
        self,
        browser_type: str = "chromium",
        headless: bool = True,
        timeout_seconds: float = 30.0,
    ) -> Any:
        """Launch a controlled browser process instance."""

    @abstractmethod
    async def create_context(
        self,
        browser: Any,
        user_data_dir: str | None = None,
        viewport: dict[str, int] | None = None,
    ) -> Any:
        """Create an isolated browser context."""

    @abstractmethod
    async def create_page(self, context: Any) -> Any:
        """Create a new page/tab within the given context."""

    @abstractmethod
    async def close_page(self, page: Any) -> None:
        """Close an individual page."""

    @abstractmethod
    async def close_context(self, context: Any) -> None:
        """Close a browser context."""

    @abstractmethod
    async def close_browser(self, browser: Any) -> None:
        """Close the browser instance."""

    @abstractmethod
    async def stop_playwright(self, playwright: Any) -> None:
        """Stop the Playwright runtime instance."""

    @abstractmethod
    async def execute_action(self, page: Any, args: BrowserActionArgs) -> BrowserActionResultData:
        """Execute a browser action on the given active page."""


class PlaywrightBrowserProvider(BaseBrowserProvider):
    """Production browser provider powered by Microsoft Playwright."""

    name: str = "playwright"

    def __init__(self, default_headless: bool = True, headless: bool | None = None) -> None:
        self.default_headless = headless if headless is not None else default_headless

    async def start_playwright(self) -> Any:
        """Initialize Playwright runtime."""
        try:
            from playwright.async_api import async_playwright
            return await async_playwright().start()
        except ImportError as err:
            logger.error("Playwright package not installed: %s", err)
            raise BrowserUnavailableError("Playwright package is not installed.") from err
        except Exception as err:
            logger.error("Failed to start Playwright driver: %s", err)
            raise BrowserUnavailableError(f"Failed to start Playwright driver: {err}") from err

    async def launch_browser(
        self,
        browser_type: str = "chromium",
        headless: bool = True,
        timeout_seconds: float = 30.0,
        playwright_instance: Any = None,
    ) -> Any:
        """Launch a Chromium or Edge browser instance with strict security arguments."""
        if playwright_instance is None:
            playwright_instance = await self.start_playwright()

        # Sanitize browser type to prevent arbitrary arguments or injection
        normalized_type = browser_type.strip().lower()
        if normalized_type not in ("chromium", "edge", "msedge", "chrome", "firefox", "webkit"):
            raise BrowserStartError(f"Unsupported browser type '{browser_type}'. Supported: chromium, edge, chrome.")

        launch_args = [
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-default-apps",
            "--disable-sync",
            "--disable-translate",
            "--metrics-recording-only",
        ]

        launch_kwargs: dict[str, Any] = {
            "headless": headless,
            "args": launch_args,
            "timeout": int(timeout_seconds * 1000),
        }

        if normalized_type in ("edge", "msedge"):
            launch_kwargs["channel"] = "msedge"
        elif normalized_type == "chrome":
            launch_kwargs["channel"] = "chrome"

        try:
            target_engine = getattr(playwright_instance, "chromium" if normalized_type in ("chromium", "edge", "msedge", "chrome") else normalized_type)
            browser = await asyncio.wait_for(
                target_engine.launch(**launch_kwargs),
                timeout=timeout_seconds,
            )
            return browser
        except TimeoutError as err:
            raise BrowserStartError(f"Browser launch timed out after {timeout_seconds}s.") from err
        except Exception as err:
            logger.error("Failed to launch Playwright browser (%s): %s", browser_type, err)
            raise BrowserStartError(f"Playwright browser launch failed: {err}") from err

    async def create_context(
        self,
        browser: Any,
        user_data_dir: str | None = None,
        viewport: dict[str, int] | None = None,
    ) -> Any:
        """Create a secure, isolated browser context."""
        try:
            vp = viewport or {"width": 1280, "height": 800}
            user_agent = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36 MJ/1.0"
            )
            context = await browser.new_context(
                viewport=vp,
                user_agent=user_agent,
                java_script_enabled=True,
                ignore_https_errors=False,
            )
            return context
        except Exception as err:
            logger.error("Failed to create browser context: %s", err)
            raise BrowserContextError(str(err)) from err

    async def create_page(self, context: Any) -> Any:
        """Open a new page in context."""
        try:
            page = await context.new_page()
            page.set_default_timeout(15000)
            return page
        except Exception as err:
            logger.error("Failed to create page in browser context: %s", err)
            raise BrowserContextError(f"Failed to create new page: {err}") from err

    async def close_page(self, page: Any) -> None:
        """Close an individual page safely."""
        if page is not None:
            try:
                if not page.is_closed():
                    await page.close()
            except Exception as err:  # noqa: BLE001
                logger.debug("Page close notice: %s", err)

    async def close_context(self, context: Any) -> None:
        """Close a browser context safely."""
        if context is not None:
            try:
                await context.close()
            except Exception as err:  # noqa: BLE001
                logger.debug("Context close notice: %s", err)

    async def close_browser(self, browser: Any) -> None:
        """Close browser process safely."""
        if browser is not None:
            try:
                if browser.is_connected():
                    await browser.close()
            except Exception as err:  # noqa: BLE001
                logger.debug("Browser close notice: %s", err)

    async def stop_playwright(self, playwright: Any) -> None:
        """Stop Playwright runtime cleanly."""
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception as err:  # noqa: BLE001
                logger.debug("Playwright stop notice: %s", err)

    async def execute_action(self, page: Any, args: BrowserActionArgs) -> BrowserActionResultData:
        """Execute browser action on the active page."""
        start_time = time.perf_counter()
        action = args.action

        if page is None or page.is_closed():
            raise BrowserNavigationError("<none>", "Target page is closed or not available.")

        try:
            if args.url:
                validate_browser_url(args.url)

            # 1. Action: OPEN / OPEN_URL / NAVIGATE
            if action in (BrowserAction.OPEN, BrowserAction.OPEN_URL, BrowserAction.NAVIGATE):
                if args.url:
                    valid_url = validate_browser_url(args.url)
                    try:
                        response = await page.goto(valid_url, wait_until="domcontentloaded", timeout=args.timeout_ms)
                        status_code = response.status if response else None
                    except TimeoutError as err:
                        raise BrowserActionTimeoutError(action.value, args.timeout_ms / 1000.0) from err
                    except Exception as err:
                        raise BrowserNavigationError(valid_url, str(err)) from err
                else:
                    status_code = None

                title = await page.title()
                current_url = page.url

                return BrowserActionResultData(
                    action=action.value,
                    url=current_url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Navigated to '{current_url}' (Title: '{title}', Status: {status_code})",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                    metadata={"status_code": status_code},
                )

            # 2. Action: SEARCH
            elif action == BrowserAction.SEARCH:
                query = args.query or args.text or args.value
                if not query:
                    raise BrowserNavigationError("<search>", "Search action requires a search query string.")

                engine = (args.engine or "google").lower().strip()
                import urllib.parse
                encoded_query = urllib.parse.quote_plus(query)

                if engine == "youtube":
                    search_url = f"https://www.youtube.com/results?search_query={encoded_query}"
                elif engine == "duckduckgo":
                    search_url = f"https://duckduckgo.com/?q={encoded_query}"
                elif engine == "bing":
                    search_url = f"https://www.bing.com/search?q={encoded_query}"
                else:
                    search_url = f"https://www.google.com/search?q={encoded_query}"

                valid_url = validate_browser_url(search_url)
                try:
                    response = await page.goto(valid_url, wait_until="domcontentloaded", timeout=args.timeout_ms)
                    status_code = response.status if response else None
                except TimeoutError as err:
                    raise BrowserActionTimeoutError(action.value, args.timeout_ms / 1000.0) from err
                except Exception as err:
                    raise BrowserNavigationError(valid_url, str(err)) from err

                title = await page.title()
                current_url = page.url

                return BrowserActionResultData(
                    action=action.value,
                    url=current_url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Performed search for '{query}' on {engine} -> '{current_url}' (Title: '{title}')",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                    metadata={"query": query, "engine": engine, "status_code": status_code},
                )

            # 3. Action: TYPE / FILL
            elif action in (BrowserAction.TYPE, BrowserAction.FILL):
                val = args.value if args.value is not None else (args.text or "")
                target_selector = args.selector

                if not target_selector and not args.text:
                    raise BrowserElementNotFoundError("<empty target for typing>")

                # Resolve target locator
                elem = None
                if target_selector:
                    elem = await page.query_selector(target_selector)

                if not elem and args.text:
                    # Try semantic locator strategies
                    try:
                        loc = page.get_by_placeholder(args.text)
                        if await loc.count() > 0:
                            await loc.first.fill(val, timeout=args.timeout_ms)
                            title = await page.title()
                            return BrowserActionResultData(
                                action=action.value,
                                url=page.url,
                                title=title,
                                status="COMPLETED",
                                verified=True,
                                evidence=f"Typed '{val}' into placeholder '{args.text}' on page '{page.url}'",
                                execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                            )
                    except Exception:  # noqa: BLE001, S110
                        pass

                if not elem:
                    if target_selector:
                        raise BrowserElementNotFoundError(target_selector)
                    raise BrowserElementNotFoundError(args.text or "<unknown>")

                await page.fill(target_selector or "input", val, timeout=args.timeout_ms)
                title = await page.title()

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Typed value into '{target_selector or args.text}' on page '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 4. Action: CLICK
            elif action == BrowserAction.CLICK:
                target_selector = args.selector
                clicked = False

                if target_selector:
                    elem = await page.query_selector(target_selector)
                    if elem:
                        await page.click(target_selector, timeout=args.timeout_ms)
                        clicked = True

                if not clicked and args.text:
                    # Semantic locator: button, link, or text
                    for locator_fn in [
                        lambda: page.get_by_role("button", name=args.text),
                        lambda: page.get_by_role("link", name=args.text),
                        lambda: page.get_by_text(args.text),
                    ]:
                        try:
                            loc = locator_fn()
                            if await loc.count() > 0:
                                await loc.first.click(timeout=args.timeout_ms)
                                clicked = True
                                break
                        except Exception:  # noqa: BLE001, S112
                            continue

                if not clicked:
                    raise BrowserElementNotFoundError(target_selector or args.text or "<empty click selector>")

                await asyncio.sleep(0.3)
                title = await page.title()

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Clicked element '{target_selector or args.text}' on page '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 5. Action: SCROLL
            elif action == BrowserAction.SCROLL:
                direction = (args.direction or "down").lower().strip()
                if direction not in ("up", "down"):
                    raise BrowserScrollFailedError(direction, "Scroll direction must be 'up' or 'down'")

                pixels = min(5000, max(50, args.pixels or 500))
                delta_y = pixels if direction == "down" else -pixels

                try:
                    await page.mouse.wheel(0, delta_y)
                    await asyncio.sleep(0.15)
                except Exception as err:
                    raise BrowserScrollFailedError(direction, str(err)) from err

                title = await page.title()
                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Scrolled {direction} by {pixels}px on page '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                    metadata={"direction": direction, "pixels": pixels},
                )

            # 6. Action: BACK / GO_BACK
            elif action in (BrowserAction.BACK, BrowserAction.GO_BACK):
                try:
                    await page.go_back(wait_until="domcontentloaded", timeout=args.timeout_ms)
                except Exception as err:
                    raise BrowserHistoryFailedError("back", str(err)) from err

                title = await page.title()
                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Navigated back in history to '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 7. Action: FORWARD / GO_FORWARD
            elif action in (BrowserAction.FORWARD, BrowserAction.GO_FORWARD):
                try:
                    await page.go_forward(wait_until="domcontentloaded", timeout=args.timeout_ms)
                except Exception as err:
                    raise BrowserHistoryFailedError("forward", str(err)) from err

                title = await page.title()
                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Navigated forward in history to '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 8. Action: RELOAD
            elif action == BrowserAction.RELOAD:
                await page.reload(wait_until="domcontentloaded", timeout=args.timeout_ms)
                title = await page.title()
                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Reloaded page '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 9. Action: EXTRACT_TEXT
            elif action == BrowserAction.EXTRACT_TEXT:
                raw_text = ""
                if args.selector:
                    elem = await page.query_selector(args.selector)
                    if not elem:
                        raise BrowserElementNotFoundError(args.selector)
                    raw_text = await elem.inner_text()
                else:
                    raw_text = await page.inner_text("body")

                sanitized = sanitize_extracted_text(raw_text, max_length=args.max_length)
                title = await page.title()

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    extracted_text=sanitized,
                    status="COMPLETED",
                    verified=len(sanitized) > 0,
                    evidence=f"Extracted {len(sanitized)} characters of visible text from '{page.url}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 10. Action: INSPECT_PAGE
            elif action == BrowserAction.INSPECT_PAGE:
                title = await page.title()
                headings = []
                try:
                    h_elems = await page.query_selector_all("h1, h2")
                    for h in h_elems[:5]:
                        h_text = await h.inner_text()
                        if h_text.strip():
                            headings.append(h_text.strip())
                except Exception:  # noqa: BLE001, S110
                    pass

                body_text = await page.inner_text("body")
                page_info = BrowserPageInfo(
                    url=page.url,
                    title=title,
                    content_length=len(body_text),
                    headings=headings,
                )

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    page_info=page_info,
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Inspected page '{page.url}' (Title: '{title}', Headings: {headings})",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 11. Action: FIND_ELEMENT
            elif action == BrowserAction.FIND_ELEMENT:
                if not args.selector:
                    raise BrowserElementNotFoundError("<empty selector>")

                elements = await page.query_selector_all(args.selector)
                title = await page.title()

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    elements_found=len(elements),
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Found {len(elements)} matching element(s) for selector '{args.selector}'",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            # 12. Action: SCREENSHOT
            elif action == BrowserAction.SCREENSHOT:
                save_path = get_safe_screenshot_path(args.screenshot_path)
                await page.screenshot(path=str(save_path), full_page=args.full_page)
                title = await page.title()

                return BrowserActionResultData(
                    action=action.value,
                    url=page.url,
                    title=title,
                    screenshot_path=str(save_path),
                    status="COMPLETED",
                    verified=save_path.exists() and save_path.stat().st_size > 0,
                    evidence=f"Saved screenshot to '{save_path}' ({save_path.stat().st_size} bytes)",
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            else:
                raise BrowserNavigationError("<unknown>", f"Unsupported browser action '{action}'")

        except TimeoutError as err:
            raise BrowserActionTimeoutError(args.action.value, args.timeout_ms / 1000.0) from err
        except (
            BrowserSecurityError,
            BrowserNavigationError,
            BrowserElementNotFoundError,
            BrowserActionTimeoutError,
            BrowserScrollFailedError,
            BrowserHistoryFailedError,
            BrowserTypeFailedError,
            BrowserClickFailedError,
        ):
            raise
        except Exception as err:
            logger.error("Playwright browser action '%s' failed: %s", args.action.value, err)
            raise BrowserNavigationError(args.url or (page.url if page else "unknown"), str(err)) from err
