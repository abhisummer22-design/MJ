"""Deleting a file always needs the user's confirmation, whichever tool carries the request.

`system.file_operations` performs rename, copy, move and delete. It is registered as MEDIUM risk, and it was
only escalated to the confirmed-delete policy when the word "delete" appeared in the *target* string (the
source path), never in its `operation` argument. So `{"operation": "delete", "source": "C:/x/report.pdf"}`
was ALLOWed and the file was deleted with no prompt, by voice, by keyword routing and by anything else that
built that call. The reason to close it in the permission engine, and not only where a model's calls are
prepared, is that every caller reaches it.
"""

import pytest

from mj.domain.enums import RiskLevel
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.security.risk import assess_tool_risk


def evaluate(tool: str, **arguments: object):
    source = str(arguments.get("source") or arguments.get("path") or "system_target")
    return PermissionEngine().evaluate(
        PermissionEvaluationInput(tool_name=tool, target=source, action_arguments=dict(arguments), task_id="t", step_id="s")
    )


@pytest.mark.parametrize("operation", ["delete", "DELETE", " Delete ", "del", "remove", "erase"])
def test_delete_through_the_general_file_tool_needs_confirmation(operation: str):
    decision = evaluate("system.file_operations", operation=operation, source="C:/Users/me/Documents/report.pdf")

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION
    assert decision.risk_level == RiskLevel.HIGH


def test_the_dedicated_delete_tool_still_needs_confirmation():
    decision = evaluate("system.delete_file", source="C:/Users/me/Documents/report.pdf")

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION


@pytest.mark.parametrize("operation", ["copy", "move", "rename"])
def test_the_other_file_operations_are_not_held_up(operation: str):
    decision = evaluate(
        "system.file_operations", operation=operation, source="C:/nowhere/a-file-that-is-not-there.txt", destination="D:/nowhere/b.txt"
    )

    assert decision.decision == PermissionDecisionType.ALLOW


def test_the_risk_assessment_itself_reads_the_operation():
    risk, _, policy = assess_tool_risk("system.file_operations", None, "C:/x/report.pdf", {"operation": "delete"})

    assert risk == RiskLevel.HIGH and policy is not None and policy.confirmation_required


def test_a_call_without_arguments_is_assessed_as_before():
    risk, _, _ = assess_tool_risk("system.file_operations", None, "C:/x/report.pdf")

    assert risk == RiskLevel.MEDIUM


def test_the_word_in_the_target_still_escalates_as_it_did():
    risk, _, _ = assess_tool_risk("system.file_operations", None, "delete C:/x/report.pdf")

    assert risk == RiskLevel.HIGH
