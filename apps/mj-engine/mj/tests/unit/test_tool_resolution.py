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


# ==========================================
# Mentioning an application must not only pick a different tool - it must reach the model
# ==========================================
#
# Everything above this line asserts on *which tool* was chosen, and every case in it was already
# choosing the right one: "According to the wake word section, ..." did not launch Word, it ended in
# the canned "which app, file, or folder?" from `AgentController._execute_pipeline`. So the file went
# green while the defect was still live, because the assertion could not see it.
#
# The harm was never the tool. It is that a system action puts a `task_id` on the turn, and
# `mj/api/routes/chat.py` generates an answer through the model only when the turn completed with *no*
# task attached:
#
#     if agent_result.status == AgentStatus.COMPLETED and not agent_result.task_id:
#
# So "no wrong tool" and "reaches the model" are different claims, and this section asserts the second
# one against that exact condition rather than a proxy for it. Nothing here constructs a route, an
# entity or a request: every input goes in as a string through `handle_user_request`.


CANNED_CLARIFICATION = "I'm not sure what specific action to take here"


async def turn(text: str) -> AgentResult:
    """The `AgentResult` production builds for `text`, with nothing executed."""
    controller, _ran = controller_that_records()
    return await controller.handle_user_request(user_input=text, session_id=f"turn-{abs(hash(text))}")


def reaches_the_model(result: AgentResult) -> bool:
    """Whether `mj/api/routes/chat.py` would call the provider for this turn.

    Copied from the route rather than imported: the route needs a request, a database and a provider,
    and the condition is two comparisons. If the route's gate ever changes, this is the line that has
    to change with it.
    """
    return result.status == AgentStatus.COMPLETED and not result.task_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        # The reported defect. "word" is a Microsoft Word alias and this is a question about a document.
        "According to the wake word section, how many synthetic samples were used?",
        # The rest of the alias list. Each of these failed the same way and would have needed its own
        # entry in a stoplist of bad phrasings; none of them has one now.
        "why does Excel refuse to open the csv",
        "what does the Calculator app return for 1/0",
        "tell me about the PowerShell version installed here",
        "how do I close a Terminal tab permanently",
        "what does the cd command do in cmd",
        "spotify keeps skipping my songs",
        # Aliases that are not in the entity catalogue at all, so they never reached the broken branch
        # and are pinned here so they cannot start reaching it.
        "how do I crop an image in paint",
        "the settings app keeps asking for my pin",
        # No application named, as the control: this reached the model before the fix and must after.
        "how many synthetic samples were used?",
    ],
)
async def test_a_question_naming_an_application_still_reaches_the_model(text: str):
    """An application named in a question is not a request to act on it, and the model must be asked.

    This is the assertion that was missing. Before, every one of these turned either into a canned
    clarification or - for the ones that happened to contain a filesystem keyword - a real
    `system.open_system_location` call, and none of them reached the model, so a question about a
    document could not be answered from the documents even with retrieval working.
    """
    result = await turn(text)

    assert reaches_the_model(result), (
        f"{text!r} did not reach the model: status={result.status.value} task_id={result.task_id} "
        f"summary={result.summary!r}"
    )
    assert CANNED_CLARIFICATION not in (result.summary or ""), (
        f"{text!r} was answered with the canned clarification instead of a real one"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        # Several at once: the fix reads the shape of the sentence, not a count of applications in it.
        "does Chrome or Edge matter more than Excel for this",
        "my Notepad, Calculator and Terminal all do the same thing",
        "should I use Word or a plain text editor instead of Excel",
    ],
)
async def test_a_question_naming_several_applications_reaches_the_model(text: str):
    result = await turn(text)

    assert reaches_the_model(result), (
        f"{text!r} did not reach the model: status={result.status.value} task_id={result.task_id}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "open word-document.txt",
        "open sales-excel.csv",
        "open chrome-notes.md",
        "open notes.txt in word",
    ],
)
async def test_a_filename_containing_an_application_alias_does_not_launch_it(text: str):
    """`-` and `.` are word boundaries, so "word" in "word-document.txt" is an alias match.

    `EntityExtractor` finds `APPLICATION 'Word'` in the front of that filename, and because the same
    characters are stripped as punctuation before tokenising, every whole-word test downstream of it
    passed too. The launcher then got "Word" and the user got Microsoft Word instead of their file.

    The last case names a file *and* an application, and the application is not part of the filename,
    so opening Word is still what was asked for.
    """
    controller, ran = controller_that_records()
    await controller.handle_user_request(user_input=text, session_id=f"fn-{abs(hash(text))}")
    launched = [
        step.tool_call.arguments.get("application")
        for task in ran
        for step in task.steps
        if step.tool_call is not None and step.tool_call.tool_name == "system.open_application"
    ]
    if text == "open notes.txt in word":
        assert launched == ["Word"], f"{text!r} names an application as well as a file"
    else:
        assert not launched, f"{text!r} launched {launched} instead of opening the file"


# ==========================================
# A space is a character a filename is built from
# ==========================================
#
# `test_a_filename_containing_an_application_alias_does_not_launch_it` above covers the hyphen and
# dot shapes, and it is green, and every filename in it is joined by a character the extractor's file
# pattern and the whole-word test both agree is a separator. A space is not one of those characters,
# and a space is what most filenames contain: "word 2024.docx", "my word document.docx",
# "terminal settings.json". Nothing in that first test could have failed for those, which is why the
# defect survived it - the test covered a plausible shape and not the shape users type.
#
# Both existing vetoes miss a spaced filename, and for different reasons. `EntityExtractor._FILE_RE`
# cannot match across a space, so `open word 2024.docx` yields the entity `2024.docx` and the
# containment test compares "word" against "2024.docx" and fails. `_delimits_a_word` reads the same
# space as the prose boundary it is, and says yes, "word" is a word of its own. Either one alone
# would have caught it; together, between them, they both vouch for the launch.


def acts_on_an_application(ran: list[Task]) -> list[tuple[str, str]]:
    """Every (tool, argument) with which this turn would launch or close a program."""
    acting: list[tuple[str, str]] = []
    for task in ran:
        for step in task.steps:
            call = step.tool_call
            if call is None:
                continue
            if call.tool_name == "system.open_application":
                acting.append((call.tool_name, str(call.arguments.get("application", ""))))
            elif call.tool_name == "system.window_control" and call.arguments.get("action") == "close":
                acting.append((call.tool_name, str(call.arguments.get("target", ""))))
    return acting


async def acts_on(text: str) -> list[tuple[str, str]]:
    controller, ran = controller_that_records()
    await controller.handle_user_request(user_input=text, session_id=f"sp-{abs(hash(text))}")
    return acts_on_an_application(ran)


SPACED_FILENAMES_THAT_MUST_NOT_LAUNCH = [
    # One space, which is the shape the previous section could not have caught.
    "open word 2024.docx",
    "open excel 2024.xlsx",
    "open terminal 3.log",
    "open chrome 4.md",
    "open notepad 2.txt",
    "open cmd output.txt",
    "open spotify playlist.m3u",
    # Several spaces.
    "open my word document.docx",
    "open the excel 2024 report.xlsx",
    "open word processing notes.txt",
    # Every launch verb, not just "open".
    "launch word 2024.docx",
    "start excel 2024.xlsx",
    "run notepad 2.txt",
    # Trailing politeness and sentence punctuation around the filename.
    "open word 2024.docx please",
    "open word 2024.docx?",
    # --- not enumerated in the reported defect; found by probing the shape rather than the list ---
    # The alias sits in the MIDDLE of the name rather than in front of it.
    "open 2024 word.docx",
    # Two words between the alias and the extension.
    "open excel 2024 sales.xlsx",
    # A tab, and a non-breaking space: "a space" is not only U+0020.
    "open word\t2024.docx",
    "open word\u00a02024.docx",
    # Clause and sentence punctuation after the filename.
    "open excel 2024.xlsx, then close it",
    # A second application named after the filename, which must not save the first one.
    "close word 2024.docx and also excel",
    # A folder named after the filename.
    "open word 2024.docx in Downloads",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", SPACED_FILENAMES_THAT_MUST_NOT_LAUNCH)
async def test_a_filename_containing_a_space_does_not_launch_the_application_in_it(text: str):
    acted = await acts_on(text)

    assert not acted, f"{text!r} names a file, and it launched or closed {acted} instead"


SPACED_FILENAMES_THAT_MUST_NOT_CLOSE = [
    "close terminal 3.log",
    "quit word 4.docx",
    "exit chrome 5.md",
    "close notepad notes.txt",
    "close excel sheet.xlsx",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", SPACED_FILENAMES_THAT_MUST_NOT_CLOSE)
async def test_a_filename_containing_a_space_does_not_close_the_application_in_it(text: str):
    """The same filename, in the direction that loses unsaved work.

    A launch that was not asked for is an annoyance. A *close* that was not asked for is the user's
    unsaved document, and this is the direction that has to hold: the close cascade asks the same
    question as the launch cascade and used the same two vetoes, so a fix that only reached the launch
    side would leave the worse half of the defect live.
    """
    acted = await acts_on(text)

    assert not acted, f"{text!r} names a file, and it closed {acted} instead"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_app"),
    [
        # A multi-word alias is still an alias.
        ("open Microsoft Word", "Word"),
        # Whitespace the user actually types, all of which used to be indistinguishable from prose
        # once the file entity was only the trailing token.
        ("open  word", "Word"),
        ("open\tword", "Word"),
        ("open\nword", "Word"),
        ("open chrome", "Chrome"),
    ],
)
async def test_a_launch_command_is_not_read_as_a_filename_because_of_whitespace(text: str, expected_app: str):
    tool, args = await route(text)

    assert tool == "system.open_application", f"{text!r} stopped launching: got {tool!r}"
    assert args == {"application": expected_app}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_app"),
    [
        # No extension anywhere in the sentence, so there is no evidence of a filename in it and
        # nothing to weigh against the launch. Decided deliberately rather than left unmeasured:
        # "open terminal settings" opens the Terminal, because a rule that refused it would have to
        # invent evidence out of the *number of words after the alias*, which is a guess about the
        # user's vocabulary - and "word ko open karo", which must launch, has words after the alias.
        ("open terminal settings", "Terminal"),
        ("open my word document", "Word"),
    ],
)
async def test_a_spaced_phrase_with_no_extension_is_still_a_command(text: str, expected_app: str):
    """Pinned as it behaves, because the alternative is a worse guess.

    These are the shapes the fix cannot separate, and it is worth saying why out loud: with no
    extension in the sentence there is nothing in the text that distinguishes a filename from a
    phrase. The rule added here reads position relative to an extension, and there is no extension.
    A rule that also refused these would have to count words or classify them, which is a vocabulary
    of everything a filename may be called - the stoplist this fix exists to avoid - and it would
    have to refuse "word ko open karo" as well, which is a launch. `open word 2` is the same case:
    no dot, so no extension, so it opens Word.
    """
    tool, args = await route(text)

    assert tool == "system.open_application", f"{text!r} stopped launching: got {tool!r}"
    assert args == {"application": expected_app}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_tool"),
    [
        # The name stops at the sentence, so the file in the second sentence is not this one's.
        ("open word. then open notes.txt", "system.open_application"),
        # ...or at the clause, so "open word, then 2024.docx" is two requests and the first one is a
        # launch. Bounded deliberately: a clause delimiter between an alias and an extension means the
        # user has said something else in between.
        ("open word, then 2024.docx", "system.open_application"),
    ],
)
async def test_a_boundary_between_the_alias_and_the_extension_keeps_the_launch(text: str, expected_tool: str):
    tool, _args = await route(text)

    assert tool == expected_tool, f"{text!r} was read as one long filename: got {tool!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("spaced", "dot_adjacent"),
    [
        ("open word 2024.docx", "open word.docx"),
        ("open my word document.docx", "open worddocument.docx"),
        ("open notepad 2.txt", "open notepad.2.txt"),
        ("close excel sheet.xlsx", "close excelsheet.xlsx"),
    ],
)
async def test_a_spaced_filename_is_handled_exactly_as_a_dot_adjacent_one(spaced: str, dot_adjacent: str):
    """The equivalence the fix is claiming, pinned rather than assumed.

    A spaced filename now ends up wherever a hyphen- or dot-joined filename has always ended up, and
    that is exactly the point: the two shapes of the same filename must not be handled differently,
    because "different" meant one of them launched Word.

    What that destination is, though, is not "the file opens". Measured on this machine, `open word.docx`
    and `open notes.txt` - which were already refused before this fix - end in the degraded canned
    "I could not do that - I could not work out which action you wanted, and nothing was changed", and
    so do the spaced forms now. MJ cannot open a document by name through any of these routes, and
    that gap predates this fix and affects the dot-adjacent shapes identically. This fix removes the
    action that was harmful; it does not add a file-opening capability, and it should not be read as
    doing so.

    Asserting the two are indistinguishable is what keeps that honest. If someone later makes a
    filename reachable, this fails and the failure says which shape got left behind.
    """
    degraded = "I could not do that"
    spaced_result = await turn(spaced)
    dot_result = await turn(dot_adjacent)

    assert (spaced_result.status, bool(spaced_result.task_id)) == (
        dot_result.status,
        bool(dot_result.task_id),
    ), (
        f"{spaced!r} and {dot_adjacent!r} - the same filename, joined two ways - were handled "
        f"differently: {spaced_result.status.value}/{spaced_result.task_id} vs "
        f"{dot_result.status.value}/{dot_result.task_id}"
    )
    assert (degraded in (spaced_result.summary or "")) == (degraded in (dot_result.summary or "")), (
        f"{spaced!r} and {dot_adjacent!r} reached different answers: "
        f"{spaced_result.summary!r} vs {dot_result.summary!r}"
    )


@pytest.mark.asyncio
async def test_a_full_stop_that_ends_the_request_is_not_an_extension():
    """`ea6f88f` drew this line deliberately; the fix must not erase it.

    "open word." closes the request with a full stop and the application is what is being named.
    "open excel.csv" opens an extension and the application is a segment of a filename. The rule added
    for spaced filenames reads the same full stop, so this is the case that decides whether it kept
    the judgement or quietly replaced it - and it kept it, because a full stop with nothing after it
    can only be closing a sentence.
    """
    tool, args = await route("open word.")

    assert tool == "system.open_application"
    assert args == {"application": "Word"}

    tool, args = await route("open excel.csv")

    assert tool is None, f"'open excel.csv' became {tool!r} instead of naming a file"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_app"),
    [
        ("Open Microsoft Word", "Word"),
        ("open word", "Word"),
        ("Notepad kholo", "Notepad"),
        ("close Word", "Word"),
    ],
)
async def test_an_imperative_application_command_still_reaches_the_cascade(text: str, expected_app: str):
    """The fix narrows what counts as a command, so the commands themselves are pinned again.

    Asserted through `handle_user_request` and the tool it built, because the analyzer's decision
    alone is not the outcome: an `AgentController` cascade that declined to act would leave a question
    reaching the model with a perfectly correct SYSTEM_TOOL decision behind it.
    """
    tool, args = await route(text)

    assert args.get("application") == expected_app or args.get("target") == expected_app
    assert tool in ("system.open_application", "system.window_control"), (
        f"{text!r} stopped being an application command and reached {tool!r}"
    )


@pytest.mark.asyncio
async def test_a_bare_application_name_is_still_a_command_not_a_question():
    """A message that is nothing but a name asks for the program, and has always done so.

    The other half of the narrowing: if a name on its own stopped counting as a command, "chrome"
    would reach the model and be answered in prose instead of opening a browser.
    """
    result = await turn("notepad please")

    assert not reaches_the_model(result), "a bare application name was answered in prose"
    assert result.task_id is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "why is Chrome using so much memory",
        "chrome kitna ram use kar raha hai",
        "chrome kitni memory le raha hai",
    ],
)
async def test_a_question_about_what_an_application_is_using_is_measured_not_answered(text: str):
    """Naming an application is not only asking to launch it - sometimes it is asking to measure it.

    The other reading of an application entity, and the reason the entity branch could not simply be
    deleted. There is a real number on the machine behind this sentence, MJ has a tool that reads it,
    and a model with no access to it will produce a plausible figure instead of the user's. So these
    reach `system.process_monitor` - not the model, and never the launcher.
    """
    tool, args = await route(text)

    assert tool == "system.process_monitor", f"{text!r} became {tool!r} instead of a process lookup"
    assert args.get("query") == "chrome"
    assert not reaches_the_model(await turn(text)), (
        f"{text!r} was answered in prose by a model that cannot see process memory"
    )
