"""Running the test suite must never touch the real desktop.

The power and radio backends refused outright under APP_ENV=test from the start, because a test that
reached them by mistake would shut down or disconnect the machine running the suite. Window control
and the browser had no such guard - so running pytest was enough to open real Chrome windows over the
developer's own session, repeatedly, and to move or close whatever they were using.

The safety here is refusing, not faking. Nothing is stubbed out: the same code path that would open
a window in production raises instead. That is deliberate - a fake would let a test assert that MJ
can open a browser without ever proving it can.
"""

import pytest

from mj.core.config import Settings
from mj.tools.system.windows.errors import WindowOperationFailedError
from mj.tools.web.browser.errors import BrowserUnavailableError


@pytest.fixture
def test_env(monkeypatch):
    """Force the test environment explicitly, so the guard cannot be passed by accident."""
    settings = Settings(_env_file=None, APP_ENV="test")
    monkeypatch.setattr("mj.tools.system.windows.service.get_settings", lambda: settings)
    monkeypatch.setattr("mj.tools.web.browser.service.get_settings", lambda: settings)
    return settings


# ==========================================
# Window control
# ==========================================


@pytest.mark.asyncio
async def test_window_control_refuses_while_tests_are_running(test_env):
    from mj.tools.system.windows.service import WindowsWindowService

    with pytest.raises(WindowOperationFailedError, match="switched off in the test environment"):
        await WindowsWindowService().execute_action(action="close", target="notepad")


@pytest.mark.asyncio
async def test_every_window_action_is_refused_not_just_close(test_env):
    """Any action that moves or closes a window is the same hazard as closing one."""
    from mj.tools.system.windows.service import WindowsWindowService

    for action in ("focus", "minimize", "maximize", "restore", "close", "move", "resize", "snap"):
        with pytest.raises(WindowOperationFailedError):
            await WindowsWindowService().execute_action(action=action, target="notepad")


@pytest.mark.asyncio
async def test_window_control_is_refused_before_anything_is_looked_at(test_env):
    """The guard must come first: a real query before the refusal would still be reaching the desktop."""
    from mj.tools.system.windows.service import WindowsWindowService

    service = WindowsWindowService()
    called: list[str] = []
    service._execute_internal = lambda **kwargs: called.append("executed")  # type: ignore[method-assign]

    with pytest.raises(WindowOperationFailedError):
        await service.execute_action(action="close", target="notepad")

    assert called == [], "the window provider was reached despite the test environment"


# ==========================================
# Browser
# ==========================================


@pytest.mark.asyncio
async def test_browser_actions_are_refused_while_tests_are_running(test_env):
    from mj.tools.web.browser.service import BrowserService

    with pytest.raises(BrowserUnavailableError, match="switched off in the test environment"):
        await BrowserService().execute_action({"action": "navigate", "url": "https://example.com"})


@pytest.mark.asyncio
async def test_opening_a_browser_is_refused_while_tests_are_running(test_env):
    """Opening a browser is a session lifecycle operation, and it is the one that launches a window."""
    from mj.tools.web.browser.service import BrowserService

    with pytest.raises(BrowserUnavailableError, match="switched off in the test environment"):
        await BrowserService().manage_session({"action": "open", "url": "https://example.com"})


@pytest.mark.asyncio
async def test_no_browser_provider_is_started_while_tests_are_running(test_env):
    """The guard must come before Playwright is asked for a browser."""
    from mj.tools.web.browser.service import BrowserService

    service = BrowserService()
    started: list[str] = []
    service.provider.ensure_session = lambda *a, **k: started.append("launched")  # type: ignore[method-assign]

    with pytest.raises(BrowserUnavailableError):
        await service.execute_action({"action": "navigate", "url": "https://example.com"})

    assert started == [], "a real browser was launched despite the test environment"


# ==========================================
# Nothing regressed for real use
# ==========================================


@pytest.mark.asyncio
async def test_window_control_still_works_outside_the_test_environment(monkeypatch):
    """The guard keys on APP_ENV, so production and development are untouched."""
    from mj.tools.system.windows.service import WindowsWindowService

    settings = Settings(_env_file=None, APP_ENV="development")
    monkeypatch.setattr("mj.tools.system.windows.service.get_settings", lambda: settings)

    service = WindowsWindowService()
    seen: list[str] = []

    async def fake_execute(**kwargs):
        seen.append(kwargs["action"].value if hasattr(kwargs["action"], "value") else str(kwargs["action"]))
        from mj.tools.system.windows.models import WindowControlResultData

        return WindowControlResultData(action=kwargs["action"], status="COMPLETED", verified=True)

    service._execute_internal = fake_execute  # type: ignore[method-assign]

    await service.execute_action(action="focus", target="notepad")

    assert seen == ["focus"], "the guard blocked a real environment"


@pytest.mark.asyncio
async def test_reading_windows_is_still_allowed_while_tests_are_running(test_env):
    """Reading is harmless and tests legitimately need it - only movement is refused."""
    from mj.tools.system.windows.service import WindowsWindowService

    service = WindowsWindowService()
    service.provider.list_windows = lambda visible_only=True: []  # type: ignore[method-assign]
    service.provider.get_active_window = lambda: None  # type: ignore[method-assign]

    assert await service.list_windows() == []
    assert await service.get_active_window() is None