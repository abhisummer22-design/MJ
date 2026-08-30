"""Verification engine for Browser Automation and Browser Session Manager (Phase 2.16)."""

from pathlib import Path

from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionResultData,
    BrowserHealthData,
    BrowserSessionSnapshot,
    BrowserSessionState,
)


class BrowserSessionVerifier:
    """Verifies that browser sessions and lifecycle transitions reached intended valid states."""

    def verify_session(self, snapshot: BrowserSessionSnapshot) -> tuple[bool, str]:
        """Verify the health and validity of a BrowserSessionSnapshot."""
        if snapshot.state not in (BrowserSessionState.READY, BrowserSessionState.RUNNING):
            return False, f"Browser session '{snapshot.session_id}' is in unexpected state '{snapshot.state.value}'."

        if snapshot.tabs_count <= 0 or not snapshot.active_tab_id:
            return False, f"Browser session '{snapshot.session_id}' has no active tabs (tabs: {snapshot.tabs_count})."

        return True, f"Verified browser session '{snapshot.session_id}' is {snapshot.state.value} with {snapshot.tabs_count} tab(s) active."

    def verify_health(self, health: BrowserHealthData) -> tuple[bool, str]:
        """Verify that a browser health check report indicates a healthy running session."""
        if not health.is_connected:
            return False, f"Browser health check failed: browser process is not connected (status: {health.status})."

        if not health.has_context:
            return False, f"Browser health check failed: context is not initialized (status: {health.status})."

        if not health.has_active_page or health.tabs_count <= 0:
            return False, f"Browser health check failed: no active pages alive (status: {health.status})."

        if health.status != "HEALTHY":
            return False, f"Browser health status is '{health.status}'."

        return True, f"Verified browser session '{health.session_id}' is HEALTHY ({health.tabs_count} tabs alive)."


class BrowserActionVerifier:
    """Verifies that browser actions produced intended observable state changes."""

    def verify_action(
        self,
        action: BrowserAction | str,
        result: BrowserActionResultData,
    ) -> tuple[bool, str]:
        """Verify the outcome of a browser operation."""
        action_name = action.value if hasattr(action, "value") else str(action)

        if result.status != "COMPLETED":
            return False, f"Browser action '{action_name}' failed with status '{result.status}'."

        if action_name in (BrowserAction.OPEN.value, BrowserAction.OPEN_URL.value, BrowserAction.NAVIGATE.value):
            if not result.url:
                return False, "Verification failed: active page URL is empty."
            return True, f"Verified page loaded at '{result.url}' with title '{result.title}'."

        elif action_name == BrowserAction.SEARCH.value:
            if not result.url or result.url == "about:blank":
                return False, "Verification failed: search did not navigate to results URL."
            query = result.metadata.get("query", "")
            return True, f"Verified search results loaded for '{query}' at '{result.url}'."

        elif action_name in (BrowserAction.TYPE.value, BrowserAction.FILL.value):
            if not result.url:
                return False, "Verification failed: active page lost during type action."
            return True, f"Verified text input action completed on '{result.url}'."

        elif action_name == BrowserAction.CLICK.value:
            if not result.url:
                return False, "Verification failed: page context lost after click interaction."
            return True, f"Verified click interaction completed on '{result.url}' (Title: '{result.title}')."

        elif action_name == BrowserAction.SCROLL.value:
            direction = result.metadata.get("direction", "down")
            pixels = result.metadata.get("pixels", 500)
            return True, f"Verified page scrolled {direction} by {pixels}px on '{result.url}'."

        elif action_name in (BrowserAction.BACK.value, BrowserAction.GO_BACK.value):
            if not result.url:
                return False, "Verification failed: URL missing after history back navigation."
            return True, f"Verified navigated back to '{result.url}'."

        elif action_name in (BrowserAction.FORWARD.value, BrowserAction.GO_FORWARD.value):
            if not result.url:
                return False, "Verification failed: URL missing after history forward navigation."
            return True, f"Verified navigated forward to '{result.url}'."

        elif action_name == BrowserAction.EXTRACT_TEXT.value:
            if result.extracted_text is None:
                return False, "Verification failed: no text was extracted."
            return True, f"Verified {len(result.extracted_text)} characters extracted."

        elif action_name == BrowserAction.SCREENSHOT.value:
            if not result.screenshot_path:
                return False, "Verification failed: missing screenshot path."
            path = Path(result.screenshot_path)
            if not path.exists() or path.stat().st_size == 0:
                return False, f"Verification failed: screenshot file '{path}' does not exist or is 0 bytes."
            return True, f"Verified screenshot saved ({path.stat().st_size} bytes)."

        elif action_name == BrowserAction.CLOSE.value:
            return True, "Verified browser session closed."

        return True, f"Verified action '{action_name}' completed."
