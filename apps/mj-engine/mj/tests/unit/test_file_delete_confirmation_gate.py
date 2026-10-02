"""Deleting a file always needs the user's confirmation, whichever tool carries the request.

`system.file_operations` performs rename, copy, move and delete. It is registered as MEDIUM risk, and it was
only escalated to the confirmed-delete policy when the word "delete" appeared in the *target* string (the
source path), never in its `operation` argument. So `{"operation": "delete", "source": "C:/x/report.pdf"}`
was ALLOWed and the file was deleted with no prompt, by voice, by keyword routing and by anything else that
built that call. The reason to close it in the permission engine, and not only where a model's calls are
prepared, is that every caller reaches it.
"""

from typing import Any

import pytest

from mj.domain.enums import RiskLevel
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.security.risk import assess_tool_risk
from mj.tools.system.files.models import (
    DELETE_OPERATION_SPELLINGS,
    OPERATION_ALIASES,
    FileOperationArgs,
    FileOperationType,
    is_destructive_operation,
)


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
    destructive_in_the_tool = frozenset(a for a, op in OPERATION_ALIASES.items() if op is FileOperationType.DELETE)

    assert destructive_in_the_tool == DELETE_OPERATION_SPELLINGS


# ==========================================
# Whichever shape `operation` arrives in
# ==========================================
#
# `operation` reaches the policy as the raw string a model or a request sent, or as the enum member
# anything that validated it first left behind. Both are real callers: the routes validate, the agent's
# arguments do not yet. The check used to compare `str(operation)` against the spellings, which matches the
# first and silently misses the second - `str(FileOperationType.DELETE)` is `'FileOperationType.DELETE'` on
# Python 3.12 - so a validated delete was assessed as a plain copy and allowed.
#
# Every test above passes strings. That is how it survived: a check that can only see one shape is
# confirmed by the tests that only use that shape.

SOURCE = "C:/Users/me/Documents/report.pdf"


def validated_operation(spelling: str, *, dump: str | None = None) -> Any:
    """`operation` as a caller that validated it hands it over: the member, or a dumped payload."""
    args = FileOperationArgs(operation=spelling, source=SOURCE)
    return args.model_dump(**({"mode": dump} if dump else {}))["operation"] if dump else args.operation


@pytest.mark.parametrize("spelling", sorted(DELETE_OPERATION_SPELLINGS))
def test_a_validated_delete_is_destructive_too(spelling: str):
    """The alias normalises the spelling to DELETE, and DELETE has to stay DELETE all the way here."""
    decision = evaluate("system.file_operations", operation=validated_operation(spelling), source=SOURCE)

    assert decision.decision == PermissionDecisionType.REQUIRE_CONFIRMATION, (
        f"'{spelling}', already validated into the enum, deleted with no confirmation"
    )
    assert decision.risk_level == RiskLevel.HIGH


@pytest.mark.parametrize("spelling", ["delete", "del", "remove", "rm", "erase", "hatao", "mitao", "khatam"])
@pytest.mark.parametrize("shape", ["member", "model_dump", "model_dump_json"])
def test_a_delete_is_destructive_however_the_operation_arrives(spelling: str, shape: str):
    """All three shapes a caller can hold, checked against each other rather than against a fixed answer.

    The old check passed the `member` and `model_dump` cases as harmless copies, which is why nothing was
    red: it only ever saw the string shape in a test.
    """
    argument: Any = {"operation": spelling, "source": SOURCE}
    if shape == "member":
        argument["operation"] = validated_operation(spelling)
    elif shape == "model_dump":
        argument["operation"] = FileOperationArgs(operation=spelling, source=SOURCE).model_dump()["operation"]
    else:
        argument["operation"] = FileOperationArgs(operation=spelling, source=SOURCE).model_dump(mode="json")["operation"]

    risk, _, policy = assess_tool_risk("system.file_operations", None, SOURCE, argument)

    assert risk == RiskLevel.HIGH, f"'{spelling}' as {shape} was not treated as destructive"
    assert policy is not None and policy.confirmation_required


@pytest.mark.parametrize("shape", ["member", "model_dump", "model_dump_json"])
@pytest.mark.parametrize("spelling", ["rename", "copy", "move"])
def test_the_other_operations_are_not_escalated_by_having_been_validated(spelling: str, shape: str):
    """The other half of the fix: reading the enum must not make everything look destructive.

    A normalisation that matched on the wrong part of the enum member would pass the delete tests above and
    hold up every rename over HTTP.
    """
    argument: Any = {"operation": spelling, "source": SOURCE}
    if shape == "member":
        argument["operation"] = validated_operation(spelling)
    elif shape == "model_dump":
        argument["operation"] = FileOperationArgs(operation=spelling, source=SOURCE).model_dump()["operation"]
    else:
        argument["operation"] = FileOperationArgs(operation=spelling, source=SOURCE).model_dump(mode="json")["operation"]

    risk, _, _ = assess_tool_risk("system.file_operations", None, "C:/nowhere/not-a-real-file.txt", argument)

    assert risk == RiskLevel.MEDIUM, f"'{spelling}' as {shape} was escalated to {risk}"


def test_str_of_a_validated_operation_is_not_the_spelling_it_names():
    """The fact the old check turned on, asserted so it cannot be quietly believed again.

    Worth stating in its own test because a future edit to the enum - a `StrEnum` base, say - would change
    this and remove the need for the fix without anyone deciding to remove it.
    """
    assert str(FileOperationType.DELETE) == "FileOperationType.DELETE"
    assert is_destructive_operation(FileOperationType.DELETE)
    assert not is_destructive_operation(FileOperationType.COPY)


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
