"""Runs a single Gemini-issued tool call through MJ's real permission/execution pipeline.

Mirrors the single-step Task construction AgentController.handle_user_request uses for a
plain tool request (mj/agent/controller.py) so a voice tool call gets exactly the same
PermissionEngine evaluation, HIGH-risk confirmation flow, ActionOrchestrator execution, and
verification as one decided by text chat. Gemini Live only ever decides *which* tool to
call and with what arguments - whether it's actually allowed to run is decided here, the
same as everywhere else in the app. A confirmation raised this way is not voice-specific:
it's the same CONFIRMATION_REQUIRED event and DB row the text chat's ConfirmationModal
already renders, so it shows up there regardless of which channel triggered it.
"""

import uuid
from typing import Any

from mj.agent.controller import get_default_agent_controller
from mj.agent.models import AgentResult, AgentState, AgentStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall
from mj.execution.models import ExecutionContext
from mj.voice.tool_bridge import gemini_name_to_mj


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

    return await controller.loop.run_task(task, state, exec_context)
