"""Runs a single Gemini-issued tool call through MJ's real permission/execution pipeline.

Mirrors the single-step Task construction AgentController.handle_user_request uses for a
plain tool request (mj/agent/controller.py) so a voice tool call gets exactly the same
PermissionEngine evaluation, HIGH-risk confirmation flow, ActionOrchestrator execution, and
verification as one decided by text chat. Gemini Live only ever decides *which* tool to
call and with what arguments - whether it's actually allowed to run is decided here, the
same as everywhere else in the app. A confirmation raised this way is not voice-specific:
it's the same CONFIRMATION_REQUIRED event and DB row the text chat's ConfirmationModal
already renders, so it shows up there regardless of which channel triggered it.

The run is also bounded the same way it is everywhere else. `run_task` used to be awaited bare
here, while every text entry point wraps the identical call in `asyncio.wait_for`
(LLMTurnRunner.execute, ConfirmationFlow._run): a tool that hung left the voice session
awaiting it with nothing else being read, for as long as the tool cared to take. This uses that
same call - `AGENT_RUN_TIMEOUT_SECONDS`, timed out into the same FAILED AgentResult worded
"Timed out after N seconds." - rather than a second timeout idea of its own.
"""

import asyncio
import uuid
from typing import Any

from mj.agent.controller import get_default_agent_controller
from mj.agent.events import emit_agent_event
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.agent.outcome_text import outcome_text
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
from mj.execution.models import ExecutionContext
from mj.voice.tool_bridge import gemini_name_to_mj

MAX_OUTCOME_CHARS = 1500
"""How much of what a tool reported is handed back to Live; the same budget text chat gives its model."""


def outcome_of(task: Task) -> str:
    """What the task's tools reported, for the model to speak from; empty when they reported nothing.

    Live is only told that a step finished unless it is given this, so a search or a reading of the CPU could be
    run but never spoken about. Web addresses are left out: nobody wants them read out loud.
    """
    parts: list[str] = []
    for step in task.steps:
        call, outcome = step.tool_call, step.tool_result
        if call is None or outcome is None or not outcome.success or outcome.data in (None, {}, []):
            continue
        parts.append(outcome_text(call.tool_name, outcome.data, MAX_OUTCOME_CHARS, include_urls=False))
    return "\n".join(parts)


async def execute_voice_tool_call(
    gemini_tool_name: str,
    arguments: dict[str, Any],
    session_id: str,
    request_id: str,
) -> AgentResult:
    """Execute one tool call decided by Gemini Live, gated by the real permission pipeline."""
    controller = get_default_agent_controller()
    mj_tool_name = gemini_name_to_mj(gemini_tool_name)
    task_id = f"voice_task_{uuid.uuid4().hex[:8]}"

    call = ToolCall(
        call_id=f"call_{uuid.uuid4().hex[:8]}",
        tool_name=mj_tool_name,
        arguments=arguments,
        task_id=task_id,
        step_id="step_1",
    )
    step = TaskStep(
        step_id="step_1",
        task_id=task_id,
        sequence=0,
        description=f"Voice-initiated: {mj_tool_name}",
        tool_call=call,
    )
    task = Task(
        task_id=task_id,
        user_request=f"[voice] {mj_tool_name}({arguments})",
        session_id=session_id,
        conversation_id=None,
        steps=[step],
    )

    state = AgentState(
        agent_run_id=f"voice_run_{uuid.uuid4().hex[:8]}",
        request_id=request_id,
        session_id=session_id,
        task_id=task_id,
        status=AgentStatus.EXECUTING,
    )

    exec_context = ExecutionContext(
        request_id=request_id,
        session_id=session_id,
        conversation_id=None,
        task_id=task_id,
    )

    timeout = controller.config.AGENT_RUN_TIMEOUT_SECONDS
    try:
        result = await asyncio.wait_for(controller.loop.run_task(task, state, exec_context), timeout=timeout)
    except TimeoutError:
        # Worded and reported exactly as a text turn's timeout is, so the same thing is said
        # whichever channel ran the tool: `_tool_result_payload` turns this summary into what
        # Live is told, and Live speaks it.
        summary = f"Timed out after {timeout:.0f} seconds."
        await emit_agent_event(
            "AGENT_FAILED", {"agent_run_id": state.agent_run_id, "task_id": task.task_id, "error": summary}
        )
        result = AgentResult(status=AgentStatus.FAILED, task_id=task.task_id, summary=summary, error="AGENT_TIMEOUT")

    outcome = outcome_of(task)
    if outcome:
        result.metadata["outcome"] = outcome
    return result
