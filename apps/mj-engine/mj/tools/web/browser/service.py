"""Browser Automation Service orchestrating execution, verification, and session lifecycle (Phase 2.16)."""

import time
from typing import Any

from mj.core.config import get_settings
from mj.core.logging import get_logger
from mj.tools.web.browser.errors import (
    BrowserError,
    BrowserUnavailableError,
)
from mj.tools.web.browser.models import (
    BrowserAction,
    BrowserActionArgs,
    BrowserActionResultData,
    BrowserSessionArgs,
)
from mj.tools.web.browser.provider import (
    BaseBrowserProvider,
    PlaywrightBrowserProvider,
)
from mj.tools.web.browser.security import validate_browser_url
from mj.tools.web.browser.session import (
    BrowserSessionManager,
    get_default_browser_session_manager,
)
from mj.tools.web.browser.verifier import (
    BrowserActionVerifier,
    BrowserSessionVerifier,
)

logger = get_logger("mj.tools.web.browser.service")


class BrowserService:
    """High-level service managing controlled browser interactions and session lifecycles."""

    def __init__(
        self,
        provider: BaseBrowserProvider | None = None,
        session_manager: BrowserSessionManager | None = None,
        action_verifier: BrowserActionVerifier | None = None,
        session_verifier: BrowserSessionVerifier | None = None,
    ) -> None:
        self.provider = provider or PlaywrightBrowserProvider()
        # True only when nothing was injected, i.e. this is talking to a real browser. Tests inject a
        # fake provider, and a service holding a fake cannot reach the developer's desktop - so there
        # is nothing to protect, and keying the guard on this rather than on APP_ENV alone means it
        # does not have to be switched off for them.
        self._reaches_a_real_browser = provider is None
        self.session_manager = session_manager or (
            BrowserSessionManager(provider=self.provider) if provider else get_default_browser_session_manager()
        )
        self.action_verifier = action_verifier or BrowserActionVerifier()
        self.session_verifier = session_verifier or BrowserSessionVerifier()

    @staticmethod
    def _ensure_not_blocking_the_real_desktop() -> None:
        """Refuse to drive a real browser while the tests are running.

        The power and radio backends refuse outright under APP_ENV=test, because a test that reaches
        them by mistake would shut down or disconnect the machine running the suite. Launching a
        browser is the same hazard with a smaller blast radius, and it was unguarded: running the
        suite was enough to open real Chrome windows over the developer's own session, repeatedly.
        Nothing here is stubbed out for tests - the safety is in refusing, not in faking.
        """
        if get_settings().APP_ENV == "test":
            raise BrowserUnavailableError("Browser automation is switched off in the test environment.")

    def _ensure_a_real_browser_is_allowed(self) -> None:
        """The guard, narrowed to the case it exists for: a service that can actually reach a browser."""
        if self._reaches_a_real_browser:
            self._ensure_not_blocking_the_real_desktop()

    async def execute_action(
        self,
        args: BrowserActionArgs | dict,
        dry_run: bool = False,
    ) -> BrowserActionResultData:
        """Execute a browser action with safety enforcement and verification on the active session page."""
        start_time = time.perf_counter()

        if isinstance(args, dict):
            validated_args = BrowserActionArgs.model_validate(args)
        else:
            validated_args = args

        # The URL policy is judged first, and deliberately so: it is a pure check on the URL, it is
        # the primary defence, and a URL it rejects never reaches a browser at all - so the
        # environment guard below has nothing left to protect. Checking it first also means a blocked
        # request is reported as blocked, rather than as an environment refusal masking it.
        if validated_args.url:
            validate_browser_url(validated_args.url)

        self._ensure_a_real_browser_is_allowed()

        if dry_run:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return BrowserActionResultData(
                action=validated_args.action.value,
                url=validated_args.url,
                title=f"Plan to execute {validated_args.action.value}",
                status="COMPLETED",
                verified=True,
                evidence=f"[Dry-Run] Planned browser action '{validated_args.action.value}'",
                execution_time_ms=round(duration_ms, 2),
                metadata={"dry_run": True},
            )

        if validated_args.action in (BrowserAction.OPEN, BrowserAction.OPEN_URL):
            snapshot = await self.session_manager.get_or_start_session(session_id=validated_args.session_id)
            if not validated_args.url:
                return BrowserActionResultData(
                    action=validated_args.action.value,
                    url=snapshot.current_url or "about:blank",
                    title="Browser Ready",
                    status="COMPLETED",
                    verified=True,
                    evidence=f"Browser session '{validated_args.session_id}' is ready.",
                    session_snapshot=snapshot,
                    execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

        if validated_args.action == BrowserAction.CLOSE_TAB:
            tab_to_close = validated_args.tab_id
            if not tab_to_close:
                snapshot = await self.session_manager.get_snapshot(session_id=validated_args.session_id)
                tab_to_close = snapshot.active_tab_id
                if not tab_to_close:
                    raise BrowserError("No active tab to close.")

            updated_snapshot = await self.session_manager.close_tab(tab_id=tab_to_close, session_id=validated_args.session_id)
            return BrowserActionResultData(
                action=validated_args.action.value,
                url=updated_snapshot.current_url,
                title=None,
                status="COMPLETED",
                verified=True,
                evidence=f"Closed tab '{tab_to_close}' in session '{validated_args.session_id}'.",
                session_snapshot=updated_snapshot,
                execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        if validated_args.action == BrowserAction.CLOSE:
            closed = await self.session_manager.close_session(session_id=validated_args.session_id)
            if not closed:
                try:
                    await self.provider.close_browser(None)
                    closed = True
                except Exception:  # noqa: BLE001, S110
                    pass
            return BrowserActionResultData(
                action=validated_args.action.value,
                url=None,
                title=None,
                status="COMPLETED",
                verified=True,
                evidence=f"Closed browser session '{validated_args.session_id}'.",
                execution_time_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        try:
            await self.session_manager.get_or_start_session(session_id=validated_args.session_id)
            page = await self.session_manager.get_current_page(session_id=validated_args.session_id)
            result = await self.provider.execute_action(page, validated_args)
            verified, evidence = self.action_verifier.verify_action(validated_args.action, result)
            result.verified = verified
            if evidence:
                result.evidence = evidence

            # Attach session snapshot
            try:
                result.session_snapshot = await self.session_manager.get_snapshot(session_id=validated_args.session_id)
            except Exception:  # noqa: BLE001, S110
                pass

            return result

        except BrowserError:
            raise
        except Exception as err:
            logger.error("Browser service execution failed: %s", err)
            raise BrowserError(f"Browser action failed: {err}") from err

    async def manage_session(
        self,
        args: BrowserSessionArgs | dict,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute a browser session lifecycle operation."""
        # Opening a browser is a session lifecycle operation, so this path launches a real window
        # just as `execute_action` drives a real page. Guarding only one of the two would leave the
        # way in that actually starts a window open.
        self._ensure_a_real_browser_is_allowed()
        start_time = time.perf_counter()

        if isinstance(args, dict):
            validated_args = BrowserSessionArgs.model_validate(args)
        else:
            validated_args = args

        action = validated_args.action.lower()
        session_id = validated_args.session_id

        if dry_run:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return {
                "action": action,
                "session_id": session_id,
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"[Dry-Run] Planned session action '{action}' on '{session_id}'",
                "execution_time_ms": round(duration_ms, 2),
            }

        if action == "start":
            snapshot = await self.session_manager.start_session(
                session_id=session_id,
                headless=validated_args.headless,
            )
            verified, evidence = self.session_verifier.verify_session(snapshot)
            return {
                "action": action,
                "session_id": session_id,
                "snapshot": snapshot.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": verified,
                "evidence": evidence,
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action in ("get_or_start", "get"):
            snapshot = await self.session_manager.get_or_start_session(
                session_id=session_id,
                headless=validated_args.headless,
            )
            verified, evidence = self.session_verifier.verify_session(snapshot)
            return {
                "action": action,
                "session_id": session_id,
                "snapshot": snapshot.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": verified,
                "evidence": evidence,
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "health":
            health = await self.session_manager.get_health(session_id=session_id)
            verified, evidence = self.session_verifier.verify_health(health)
            return {
                "action": action,
                "session_id": session_id,
                "health": health.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": verified,
                "evidence": evidence,
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "snapshot":
            snapshot = await self.session_manager.get_snapshot(session_id=session_id)
            return {
                "action": action,
                "session_id": session_id,
                "snapshot": snapshot.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"Snapshot retrieved for session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "new_tab":
            tab_info = await self.session_manager.new_tab(session_id=session_id, url=validated_args.url)
            return {
                "action": action,
                "session_id": session_id,
                "tab": tab_info.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"Opened new tab '{tab_info.tab_id}' in session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "close_tab":
            if not validated_args.tab_id:
                raise BrowserError("Tab ID is required for close_tab operation.")
            snapshot = await self.session_manager.close_tab(tab_id=validated_args.tab_id, session_id=session_id)
            return {
                "action": action,
                "session_id": session_id,
                "tab_id": validated_args.tab_id,
                "snapshot": snapshot.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"Closed tab '{validated_args.tab_id}' in session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "switch_tab":
            if not validated_args.tab_id:
                raise BrowserError("Tab ID is required for switch_tab operation.")
            snapshot = await self.session_manager.switch_tab(tab_id=validated_args.tab_id, session_id=session_id)
            return {
                "action": action,
                "session_id": session_id,
                "tab_id": validated_args.tab_id,
                "snapshot": snapshot.model_dump(mode="json"),
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"Switched to tab '{validated_args.tab_id}' in session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "list_tabs":
            tabs = await self.session_manager.list_tabs(session_id=session_id)
            return {
                "action": action,
                "session_id": session_id,
                "tabs": [t.model_dump(mode="json") for t in tabs],
                "tabs_count": len(tabs),
                "status": "COMPLETED",
                "verified": True,
                "evidence": f"Listed {len(tabs)} tabs in session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        elif action == "close":
            closed = await self.session_manager.close_session(session_id=session_id)
            return {
                "action": action,
                "session_id": session_id,
                "status": "COMPLETED",
                "verified": closed,
                "evidence": f"Closed session '{session_id}'.",
                "execution_time_ms": round((time.perf_counter() - start_time) * 1000.0, 2),
            }

        else:
            raise BrowserError(f"Unsupported session action '{action}'")

    async def close(self) -> None:
        """Terminate all active browser sessions and clean up temporary state."""
        await self.session_manager.close_all()
