"""Regression tests for the controller's keyword tool resolution.

Caught live: the router tags any sentence naming a known application as
APPLICATION_CONTROL, and the resolver treated that tag alone as "launch it". So
"chrome process dhundo" and "chrome kitna ram use kar raha hai" both launched Chrome
instead of answering about it.

Caught live again, in the same family: `resolve_system_target_capability` falls through to
APPLICATION_CONTROL for every sentence it does not recognise, so *mentioning* an app was enough.
"According to the wake word section, how many synthetic samples were used?" tried to launch
Microsoft Word, and "how do I close a Terminal tab permanently?" tried to close the user's terminal.

**Every test here drives the real request path**, `AgentController.handle_user_request`, and reads the
tool off the task it built. It did not used to: these tests called `_resolve_tool_and_args` with a
hand-built `SimpleNamespace` for the route and for the entities. Those two objects are exactly the
inputs production builds differently - a real `RouteDecision` from `DecisionRouter`, and a real
`ResolvedRequest` from `EntityService`, whose entities carry an `entity_type` the stand-ins did not -
so a test written against them can pass while the running app does the opposite thing. That is what
happened: a typed check introduced a real bug that this file's fakes could not see.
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


async def route(text: str) -> tuple[str | None, dict[str, Any]]:
    """The tool the production pipeline chose for `text`, or `(None, {})` for a conversational turn.

    `handle_user_request` runs the whole chain - normalise, extract entities, reason, decide the
    capability, pick the tool - so a test cannot pass by asserting on a route it invented.
    """
    controller, ran = controller_that_records()
    await controller.handle_user_request(user_input=text, session_id=f"res-{abs(hash(text))}")
    if not ran:
        return None, {}
    call = ran[0].steps[0].tool_call
    assert call is not None
    return call.tool_name, dict(call.arguments)


# ==========================================
# Naming an app is not asking to launch it
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    ["chrome process dhundo", "chrome ka process dhundo"],
)
async def test_process_lookup_is_not_treated_as_a_launch(text: str):
    tool, args = await route(text)

    assert tool == "system.process_monitor"
    assert args["query"] == "chrome"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "chrome kitna ram use kar raha hai",
        "chrome kitni memory le raha hai",
    ],
)
async def test_resource_question_about_an_app_is_a_process_lookup(text: str):
    tool, args = await route(text)

    assert tool == "system.process_monitor"
    assert args == {"action": "find", "query": "chrome"}


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["chrome ka cpu usage batao"])
async def test_a_cpu_question_about_an_app_is_not_a_process_lookup_either(text: str):
    """A case this file used to assert the opposite of, because it forced the route.

    `"chrome ka cpu usage batao"` was in this file's app-resource list and passed - but only because the
    test handed `_resolve_tool_and_args` a route whose capability was APPLICATION_CONTROL. Measured
    through the real path on both the pristine cde8066 tree and this one, `resolve_system_target_capability`
    reads the word "cpu" as PROCESS_MONITORING, so the app-resource branch is never reached and the turn is
    conversational. Unchanged by this fix; pinned here so the assertion matches the running app.
    """
    tool, _args = await route(text)

    assert tool is None


# ==========================================
# An app in a sentence is not an app command
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        # The reported defect: "word" is a Microsoft Word alias, and this is a question about a document.
        "According to the wake word section, how many synthetic samples were used?",
        "Summarise what the handover notes say about the custom wake word, please.",
        "Summarise the Word count in this document.",
        "How many words are in this document?",
        # The rest of the alias list, which all failed the same way and would each have needed their
        # own entry in a stoplist of bad phrasings.
        "Why does Excel refuse to open the csv?",
        "What does the Calculator app return for 1/0?",
        "Tell me about the PowerShell version installed here.",
        "What is in my Paint palette folder?",
        "Where are the Windows Store settings stored?",
        "How do I change the Music volume in Settings?",
        # A mention of an app inside a command to do something else is still not an app command.
        "How do I close a Terminal tab permanently?",
    ],
)
async def test_mentioning_an_application_is_not_a_command_to_open_or_close_it(text: str):
    tool, _args = await route(text)

    assert tool not in ("system.open_application", "system.window_control"), (
        f"{text!r} names an application in ordinary prose and was treated as a command to act on it"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "gym-membership.txt",
        "What is written in gym-membership.txt?",
        "Open C:\\Users\\me\\gym-membership.txt",
        "open quarterly report.pdf",
        "my cv.docx",
    ],
)
async def test_a_filename_is_never_an_application_name(text: str):
    """The launcher resolves a name against a catalogue of programs; a filename is not one.

    Before this, `_first_entity` returned the first entity of *any* type, so "Open <path>" handed
    `system.open_application` the filename itself and the launcher went looking for a program called
    "gym-membership.txt".
    """
    controller, ran = controller_that_records()
    await controller.handle_user_request(user_input=text, session_id=f"file-{abs(hash(text))}")
    for task in ran:
        for step in task.steps:
            assert step.tool_call is not None
            assert not str(step.tool_call.arguments.get("application", "")).endswith(
                (".txt", ".pdf", ".docx")
            ), f"{text!r} was routed as an application named after a file"
            assert not str(step.tool_call.arguments.get("target", "")).endswith(
                (".txt", ".pdf", ".docx")
            ), f"{text!r} was routed as a window named after a file"


# ==========================================
# Launching still works
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_app"),
    [
        ("chrome kholo", "Chrome"),
        ("notepad open karo", "Notepad"),
        ("launch chrome", "Chrome"),
        ("chrome khol do", "Chrome"),
        ("Open Microsoft Word", "Word"),
        ("Open Word", "Word"),
        ("launch Word", "Word"),
        ("start Word", "Word"),
        ("run Word", "Word"),
        ("open Excel", "Excel"),
        ("open Notepad", "Notepad"),
        ("open Terminal", "Terminal"),
    ],
)
async def test_launch_verbs_still_launch(text: str, expected_app: str):
    tool, args = await route(text)

    assert tool == "system.open_application"
    assert args == {"application": expected_app}


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["chrome", "notepad", "cmd"])
async def test_a_bare_app_name_still_launches(text: str):
    """With no other intent in the sentence, the message *is* the request."""
    tool, _args = await route(text)

    assert tool == "system.open_application"


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["google chrome"])
async def test_google_chrome_is_not_a_bare_app_name_it_is_a_search(text: str):
    """Another assertion this file used to make against a route it had invented.

    `EntityExtractor` reads "google" as the search engine before it reads "chrome" as the browser, so
    production never produced a bare-app request for this string. Measured conversational on both the
    pristine cde8066 tree and this one, and it is a search/ambiguity question rather than an
    application-command one, so it is out of scope for this fix - but it is pinned rather than dropped,
    because the old bare-name test would have started passing for the wrong reason.
    """
    tool, _args = await route(text)

    assert tool is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "app"),
    [
        ("close word", "word"),
        ("close Word", "word"),
        ("close notepad", "notepad"),
        ("notepad band karo", "notepad"),
    ],
)
async def test_closing_still_closes(text: str, app: str):
    tool, args = await route(text)

    assert tool == "system.window_control"
    assert args["action"] == "close"
    assert app in str(args["target"]).lower()


# ==========================================
# No regressions elsewhere in the cascade
# ==========================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_tool"),
    [
        ("top cpu processes dikhao", "system.process_monitor"),
        ("volume kitna hai", "system.volume_control"),
        ("brightness 50 percent kar do", "system.brightness_control"),
        ("rename notes draft.md to final.md", "system.file_operations"),
    ],
)
async def test_other_intents_are_unaffected(text: str, expected_tool: str):
    tool, _ = await route(text)

    assert tool == expected_tool


@pytest.mark.asyncio
async def test_unmatched_request_still_resolves_to_nothing():
    """Never fabricate an action for a sentence no tool understands."""
    tool, _args = await route("zzz qwerty nonsense")

    assert tool is None
