"""Unit tests for what a voice tool call hands back to Gemini Live.

Live used to be told only that a step finished, whatever the tool had found: a web search could be run and never
spoken about, and so could a reading of the CPU. These tests cover the part that carries the answer back.
"""

from types import SimpleNamespace
from typing import Any

from mj.agent.models import AgentResult, AgentStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall, ToolResult
from mj.voice.live_session import SYSTEM_INSTRUCTION, _tool_result_payload
from mj.voice.tool_executor import outcome_of

SEARCH = {
    "query": "latest gemini model",
    "results": [
        {
            "title": "Gemini models",
            "url": "https://ai.google.dev/gemini-api/docs/models",
            "snippet": "The newest Gemini models are Gemini 3.8 Flash and Gemini 3.8 Live.",
            "source_domain": "ai.google.dev",
            "rank": 1,
        }
    ],
    "total_found": 1,
    "status": "COMPLETED",
}


def _task_with(tool_name: str, data: Any, *, success: bool = True) -> Task:
    call = ToolCall(call_id="c1", tool_name=tool_name, arguments={}, task_id="t1", step_id="s1")
    result = ToolResult(call_id="c1", tool_name=tool_name, success=success, data=data)
    step = TaskStep(step_id="s1", task_id="t1", sequence=0, description="d", tool_call=call, tool_result=result)
    return Task(task_id="t1", user_request="[voice] test", session_id="s", conversation_id=None, steps=[step])


def test_what_a_search_found_is_handed_back_without_web_addresses():
    outcome = outcome_of(_task_with("web.search", SEARCH))

    assert "Gemini 3.8 Flash" in outcome and "ai.google.dev" in outcome
    assert "http" not in outcome  # nobody wants an address read out loud


def test_any_other_tool_hands_back_what_it_reported():
    outcome = outcome_of(_task_with("system.volume_control", {"volume_percent": 42, "muted": False}))

    assert outcome == '{"volume_percent":42,"muted":false}'


def test_a_failed_tool_or_one_that_reported_nothing_hands_back_nothing():
    assert outcome_of(_task_with("web.search", SEARCH, success=False)) == ""
    assert outcome_of(_task_with("system.clear_chat", None)) == ""
    assert outcome_of(_task_with("system.clear_chat", {})) == ""


def test_live_is_given_the_outcome_and_told_what_to_do_with_it():
    result = AgentResult(
        status=AgentStatus.COMPLETED,
        summary="All 1 task step(s) completed and verified successfully.",
        metadata={"outcome": "Web search for 'x': 1 result(s), best first.\n1. Gemini models (ai.google.dev)"},
    )

    payload = _tool_result_payload(result)

    assert payload["status"] == "success"
    assert payload["result"] == result.metadata["outcome"]
    assert "result" in payload["detail"] and "completed and verified" not in payload["detail"]


def test_a_tool_that_reported_nothing_still_answers_as_it_always_did():
    result = AgentResult(status=AgentStatus.COMPLETED, summary="All 1 task step(s) completed and verified successfully.")

    assert _tool_result_payload(result) == {"status": "success", "detail": result.summary}
    bare = SimpleNamespace(status=AgentStatus.COMPLETED, summary="done", error=None)  # no metadata at all
    assert _tool_result_payload(bare) == {"status": "success", "detail": "done"}


def test_failures_and_waiting_for_approval_are_reported_as_before():
    failed = AgentResult(status=AgentStatus.FAILED, summary="Nope", error="X", metadata={"outcome": "ignored"})
    waiting = AgentResult(status=AgentStatus.WAITING_CONFIRMATION, summary="Ask")

    assert _tool_result_payload(failed) == {"status": "failed", "detail": "Nope"}
    assert _tool_result_payload(waiting)["status"] == "pending_confirmation"


def test_the_instruction_sends_fresh_questions_to_a_search_and_still_allows_naming_other_models():
    assert "web__search" in SYSTEM_INSTRUCTION
    assert "latest" in SYSTEM_INSTRUCTION.lower()
    assert "MJ" in SYSTEM_INSTRUCTION  # the identity rule stays
    assert "doosre models ke naam lena theek hai" in SYSTEM_INSTRUCTION  # "latest Gemini model?" has to be answerable
