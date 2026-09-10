"""Regression tests for the controller's keyword tool resolution.

Caught live: the router tags any sentence naming a known application as
APPLICATION_CONTROL, and the resolver treated that tag alone as "launch it". So
"chrome process dhundo" and "chrome kitna ram use kar raha hai" both launched Chrome
instead of answering about it.
"""

from types import SimpleNamespace
from typing import Any

import pytest

from mj.agent.controller import AgentController
from mj.decision.models import TargetCapability


def _route(capability: Any = None) -> SimpleNamespace:
    return SimpleNamespace(target_capability=capability, route_type=None, source_decision=None)


def _entities(*values: str) -> SimpleNamespace:
    return SimpleNamespace(entities=[SimpleNamespace(normalized_value=v) for v in values])


@pytest.fixture(scope="module")
def controller() -> AgentController:
    return AgentController()


# ==========================================
# Naming an app is not asking to launch it
# ==========================================


@pytest.mark.parametrize(
    "text",
    ["chrome process dhundo", "chrome ka process dhundo"],
)
def test_process_lookup_is_not_treated_as_a_launch(controller: AgentController, text: str):
    tool, args = controller._resolve_tool_and_args(
        _route(TargetCapability.APPLICATION_CONTROL), _entities("Chrome"), text
    )

    assert tool == "system.process_monitor"
    assert args["query"] == "chrome"


@pytest.mark.parametrize(
    "text",
    [
        "chrome kitna ram use kar raha hai",
        "chrome ka cpu usage batao",
        "chrome kitni memory le raha hai",
    ],
)
def test_resource_question_about_an_app_is_a_process_lookup(controller: AgentController, text: str):
    tool, args = controller._resolve_tool_and_args(
        _route(TargetCapability.APPLICATION_CONTROL), _entities("Chrome"), text
    )

    assert tool == "system.process_monitor"
    assert args == {"action": "find", "query": "chrome"}


# ==========================================
# Launching still works
# ==========================================


@pytest.mark.parametrize(
    ("text", "expected_app"),
    [
        ("chrome kholo", "Chrome"),
        ("notepad open karo", "Notepad"),
        ("launch chrome", "Chrome"),
        ("chrome khol do", "Chrome"),
    ],
)
def test_launch_verbs_still_launch(controller: AgentController, text: str, expected_app: str):
    tool, args = controller._resolve_tool_and_args(
        _route(TargetCapability.APPLICATION_CONTROL), _entities(expected_app), text
    )

    assert tool == "system.open_application"
    assert args == {"application": expected_app}


def test_a_bare_app_name_still_launches(controller: AgentController):
    """With no other intent in the sentence, the capability tag is all there is to go on."""
    tool, args = controller._resolve_tool_and_args(
        _route(TargetCapability.APPLICATION_CONTROL), _entities("Chrome"), "chrome"
    )

    assert tool == "system.open_application"
    assert args == {"application": "Chrome"}


# ==========================================
# No regressions elsewhere in the cascade
# ==========================================


@pytest.mark.parametrize(
    ("text", "expected_tool"),
    [
        ("top cpu processes dikhao", "system.process_monitor"),
        ("volume kitna hai", "system.volume_control"),
        ("system info do", "system.get_system_info"),
        ("brightness 50 percent kar do", "system.brightness_control"),
    ],
)
def test_other_intents_are_unaffected(controller: AgentController, text: str, expected_tool: str):
    tool, _ = controller._resolve_tool_and_args(_route(), None, text)

    assert tool == expected_tool


def test_unmatched_request_still_resolves_to_nothing(controller: AgentController):
    """Never fabricate an action for a sentence no tool understands."""
    tool, args = controller._resolve_tool_and_args(_route(), None, "zzz qwerty nonsense")

    assert tool is None
    assert args == {}
