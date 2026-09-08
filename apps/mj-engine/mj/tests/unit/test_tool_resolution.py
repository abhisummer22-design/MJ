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


# ==========================================
# Gmail (Phase 4)
# ==========================================


@pytest.mark.parametrize(
    "text",
    ["check my email", "koi naya mail aaya", "mera inbox dikhao", "gmail dikhao"],
)
def test_asking_about_mail_reads_the_inbox(controller: AgentController, text: str):
    tool, args = controller._resolve_tool_and_args(_route(), None, text)

    assert tool == "gmail.inbox"
    assert args["max_results"] == 10


@pytest.mark.parametrize("text", ["unread emails dikhao", "naye mail batao", "koi email jo maine nahi padhe"])
def test_unread_becomes_a_filter_rather_than_a_local_scan(controller: AgentController, text: str):
    tool, args = controller._resolve_tool_and_args(_route(), None, text)

    assert tool == "gmail.inbox"
    assert args["filters"] == ["unread"]


def test_opening_the_inbox_does_not_launch_an_application(controller: AgentController):
    """"open my inbox" hits the launch-verb rule before Gmail existed, which started an
    app instead of showing mail."""
    tool, _ = controller._resolve_tool_and_args(_route(TargetCapability.APPLICATION_CONTROL), None, "open my inbox")

    assert tool == "gmail.inbox"


def test_searching_mail_does_not_search_the_filesystem(controller: AgentController):
    """"search"/"find" otherwise resolve to system.search_files, which would look for a
    file called "invoice" on disk instead of the email about it."""
    tool, args = controller._resolve_tool_and_args(_route(), None, "search my emails for invoice")

    assert tool == "gmail.search"
    assert args["query"] == "invoice"


def test_an_address_in_the_request_becomes_a_sender_filter(controller: AgentController):
    tool, args = controller._resolve_tool_and_args(_route(), None, "emails from billing@example.com dikhao")

    assert tool == "gmail.search"
    assert args["sender"] == "billing@example.com"


@pytest.mark.parametrize("text", ["summarize my emails", "mere mails ka summary do"])
def test_summary_requests_reach_the_summarize_tool(controller: AgentController, text: str):
    tool, _ = controller._resolve_tool_and_args(_route(), None, text)

    assert tool == "gmail.summarize"


@pytest.mark.parametrize(
    "text",
    ["boss ko email bhejo ki kal nahi aaunga", "write an email to john", "reply to that mail"],
)
def test_composing_is_left_to_the_planner_not_resolved_by_keyword(controller: AgentController, text: str):
    """A keyword rule cannot write an email worth sending - it would put the raw command
    text into a real draft in the user's account - so it declines and lets a model do it."""
    tool, _ = controller._resolve_tool_and_args(_route(), None, text)

    assert tool != "gmail.draft"
    assert tool != "gmail.send"


def test_keyword_resolution_never_sends_mail(controller: AgentController):
    """Sending is irreversible and leaves the machine; it needs an approved draft behind
    it, never a keyword match."""
    for text in [
        "send email to a@b.com",
        "mail bhej do",
        "email bhejo",
        "check my email",
        "unread mails",
        "gmail kholo",
    ]:
        tool, _ = controller._resolve_tool_and_args(_route(), None, text)
        assert tool != "gmail.send"


def test_non_mail_requests_are_not_captured_by_the_gmail_rule(controller: AgentController):
    """The mail keywords are matched as whole words so ordinary requests still route
    where they did before."""
    tool, _ = controller._resolve_tool_and_args(_route(TargetCapability.APPLICATION_CONTROL), _entities("Notepad"), "notepad kholo")

    assert tool == "system.open_application"
