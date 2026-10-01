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
from mj.tools.system.files.models import OPERATION_ALIASES, FileOperationType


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


def test_every_spelling_the_tool_accepts_as_delete_needs_confirmation():
    """Walk the tool's own alias map, so a new destructive spelling cannot slip in unnoticed.

    The permission layer used to keep its own hand-written set of four spellings while the tool
    accepted eight. `rm`, `hatao`, `mitao` and `khatam` were therefore never seen as destructive and
    deleted a file with nothing to approve. Deriving the set from the alias map closes that, and this
    test is what keeps it closed: reintroduce a separate list and this fails on the new spelling.
    """
    destructive = sorted(
        alias
        for alias, operation in OPERATION_ALIASES.items()
        if operation is FileOperationType.DELETE
    )

    assert destructive, "the alias map no longer contains any destructive spelling - investigate before trusting this"

    for spelling in destructive:
        decision = evaluate("system.file_operations", operation=spelling, source="C:/Users/me/Documents/report.pdf")

        assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION, f"'{spelling}' deleted with no confirmation"
        assert decision.risk_level == RiskLevel.HIGH, f"'{spelling}' was not treated as destructive"


def test_the_policy_layer_and_the_tool_agree_on_what_deletes():
    """The two must not drift apart again - that drift was the vulnerability."""
    from mj.security.risk import _delete_operation_spellings

    destructive_in_the_tool = {a for a, op in OPERATION_ALIASES.items() if op is FileOperationType.DELETE}

    assert _delete_operation_spellings() == frozenset(destructive_in_the_tool)


@pytest.mark.parametrize("phrase", ["confirm this setting", "give me the information", "keep the room warm"])
def test_short_destructive_spellings_are_not_matched_inside_ordinary_words(phrase: str):
    """`rm` must not be substring-matched: it would demand confirmation for harmless requests.

    The exact alias check is what guarantees no delete is missed; this backstop only covers a call
    whose `operation` is absent, and at that cost it has to stay conservative.
    """
    risk, _, _ = assess_tool_risk("system.file_operations", None, phrase, {"operation": "copy"})

    assert risk == RiskLevel.MEDIUM


def test_an_absent_operation_is_still_caught_by_the_users_own_words():
    risk, _, _ = assess_tool_risk("system.file_operations", None, "please hata do the old report", {"operation": "copy"})

    assert risk == RiskLevel.HIGH
