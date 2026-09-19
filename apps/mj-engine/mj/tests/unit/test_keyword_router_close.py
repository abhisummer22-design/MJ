"""The keyword router (what handles a message when no AI model can be reached) must not do the opposite.

"close notepad" and "notepad band karo" name an application, and the router's last rule for a named
application was "launch it": both opened Notepad. A control command that does the reverse of what was asked
is worse than one that does nothing, and this router is exactly the one a user is left with when the AI
endpoint is down.
"""

from typing import Any

import pytest

from mj.agent import AgentController, AgentResult, AgentStatus
from mj.domain.enums import TaskStepStatus
from mj.domain.task import Task
from mj.domain.tool import ToolResult


def controller_that_records() -> tuple[AgentController, list[Task]]:
    controller = AgentController()
    ran: list[Task] = []

    async def fake_run_task(task: Task, state: Any, context: Any) -> AgentResult:
        ran.append(task)
        for step in task.steps:
            step.status = TaskStepStatus.COMPLETED
            assert step.tool_call is not None
            step.tool_result = ToolResult(call_id=step.tool_call.call_id, tool_name=step.tool_call.tool_name, data={})
        return AgentResult(status=AgentStatus.COMPLETED, task_id=task.task_id, summary="ok", verified=True)

    controller.loop.run_task = fake_run_task  # type: ignore[method-assign]
    return controller, ran


async def route(text: str) -> tuple[str, dict[str, Any]]:
    controller, ran = controller_that_records()
    await controller.handle_user_request(user_input=text, session_id=f"kw-{abs(hash(text))}")
    assert ran, f"{text!r} was not routed to any tool"
    call = ran[0].steps[0].tool_call
    assert call is not None
    return call.tool_name, call.arguments


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "app"),
    [
        ("close notepad", "notepad"),
        ("notepad band karo", "notepad"),
        ("chrome band kar do", "chrome"),
        ("calculator bandh karo", "calculator"),
        ("quit chrome", "chrome"),
    ],
)
async def test_closing_an_app_by_keyword_closes_it_and_never_opens_it(text: str, app: str):
    tool, arguments = await route(text)

    assert tool == "system.window_control"
    assert arguments["action"] == "close"
    assert app in str(arguments["target"]).lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(("text", "app"), [("notepad kholo", "notepad"), ("open chrome", "chrome"), ("calculator chalu karo", "calculator")])
async def test_opening_an_app_by_keyword_still_opens_it(text: str, app: str):
    tool, arguments = await route(text)

    assert tool == "system.open_application"
    assert app in str(arguments["application"]).lower()
