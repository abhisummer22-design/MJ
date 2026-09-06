"""Unit tests for BrowserSessionArgs' 'command'/'operation' alias for 'action'."""

from mj.tools.web.browser.models import BrowserSessionArgs


def test_accepts_real_action_field_unchanged():
    args = BrowserSessionArgs.model_validate({"action": "new_tab"})
    assert args.action == "new_tab"


def test_command_alias_maps_to_action():
    """Verified live: Gemini Live sends 'command' rather than 'action' for this tool."""
    args = BrowserSessionArgs.model_validate({"command": "new_tab"})
    assert args.action == "new_tab"


def test_operation_alias_maps_to_action():
    args = BrowserSessionArgs.model_validate({"operation": "close_tab"})
    assert args.action == "close_tab"


def test_explicit_action_wins_over_alias():
    args = BrowserSessionArgs.model_validate({"action": "new_tab", "command": "close_tab"})
    assert args.action == "new_tab"


def test_no_action_or_alias_falls_back_to_default():
    args = BrowserSessionArgs.model_validate({})
    assert args.action == "get_or_start"
