"""Unit tests for ProcessMonitorArgs' process-name aliases and find-by-default behavior.

Reproduces a real production voice call: Live invoked system.process_monitor with
{'executable_name': 'chrome'}, which was silently dropped, leaving the tool to list the
top 20 processes by CPU and report that as verified success.
"""

import pytest

from mj.tools.system.processes.models import ProcessAction, ProcessMonitorArgs


@pytest.mark.parametrize("alias", ["executable_name", "process_name", "app_name", "name"])
def test_process_name_aliases_map_to_query(alias: str):
    args = ProcessMonitorArgs.model_validate({alias: "chrome"})
    assert args.query == "chrome"


def test_named_process_defaults_to_find_not_list():
    """A named process with no explicit action means 'find it', not 'list everything'."""
    args = ProcessMonitorArgs.model_validate({"executable_name": "chrome"})
    assert args.action == ProcessAction.FIND


def test_query_field_still_used_directly():
    args = ProcessMonitorArgs.model_validate({"query": "chrome"})
    assert args.query == "chrome"
    assert args.action == ProcessAction.FIND


def test_explicit_action_wins_over_find_default():
    args = ProcessMonitorArgs.model_validate({"action": "list", "query": "chrome"})
    assert args.action == ProcessAction.LIST
    assert args.query == "chrome"


def test_no_name_keeps_list_default():
    args = ProcessMonitorArgs.model_validate({})
    assert args.action == ProcessAction.LIST
    assert args.query is None


def test_explicit_query_wins_over_alias():
    args = ProcessMonitorArgs.model_validate({"query": "code", "executable_name": "chrome"})
    assert args.query == "code"
