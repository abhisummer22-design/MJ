"""scripts/check_tool_calling.py: it must never run a real tool, and its graders must read what the tools would read.

The script checks the AI model by playing commands through MJ's model turn with the tool runs SIMULATED. It knows the
names of dangerous tools (shutdown, sign out, Wi-Fi off), so the property that matters is that nothing it does can
reach a real one. Here the model is scripted, so no network is used and nothing depends on an AI being available.
"""

import http.server
import importlib.util
import json
import socket
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from mj.ai.base import AIToolCall, TextDelta, ToolCallsReady
from mj.core.config import Settings
from mj.core.errors import AIEndpointUnreachableException
from mj.tools.registry import get_default_tool_registry

SCRIPT = Path(__file__).resolve().parents[5] / "scripts" / "check_tool_calling.py"


@pytest.fixture(scope="module")
def check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_tool_calling", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


class ScriptedModel:
    """Plays one scripted answer per request, and keeps the requests it was given."""

    def __init__(self, *answers: list[Any]) -> None:
        self.answers = list(answers)
        self.requests: list[Any] = []

    async def stream_events(self, request: Any, **kwargs: Any):
        self.requests.append(request)
        for event in self.answers.pop(0):
            yield event


def settings() -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="test",
        AI_BASE_URL="http://model.test/v1",
        AI_MODEL="scripted",
        AGENT_LLM_ROUTING="on",
        AGENT_LLM_ROUTER_TIMEOUT=5.0,
    )


def calls(name: str, arguments: dict[str, Any]) -> list[Any]:
    return [ToolCallsReady([AIToolCall(id="c1", name=name, arguments=arguments)])]


@pytest.fixture
def no_real_tools(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every real tool's execute fails loudly, and notes that it was reached."""
    reached: list[str] = []

    async def boom(self: Any, context: Any, arguments: dict[str, Any], dry_run: bool = False) -> Any:
        reached.append(self.name)
        raise AssertionError(f"a real tool ran: {self.name}")

    for tool in get_default_tool_registry().list_tools():
        monkeypatch.setattr(type(tool), "execute", boom)
    return reached


# ==========================================
# Nothing real can run
# ==========================================

EVERY_KIND_OF_CALL = [
    ("system__open_application", {"query": "notepad"}),
    ("system__window_control", {"action": "close", "target": "notepad"}),
    ("system__volume_control", {"action": "set", "value": 30}),
    ("system__power_control", {"action": "lock"}),
    ("system__power_control", {"action": "shutdown"}),
    ("system__power_control", {"action": "sign_out"}),
    ("system__radio_control", {"radio": "wifi", "action": "off"}),
    ("system__radio_control", {"radio": "bluetooth", "action": "on"}),
    ("system__screenshot", {}),
    ("system__delete_file", {"source": "report.txt"}),
    ("browser__navigate", {"url": "https://www.youtube.com"}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "arguments"), EVERY_KIND_OF_CALL)
async def test_no_call_the_model_makes_ever_reaches_a_real_tool(
    check: ModuleType, no_real_tools: list[str], name: str, arguments: dict[str, Any]
):
    model = ScriptedModel(calls(name, arguments), [TextDelta("done")])
    rig = check.Rig(model, settings())

    outcome = await rig.ask("do it")

    assert no_real_tools == [], f"the check ran {no_real_tools}"
    assert outcome.turn is not None
    assert outcome.calls and outcome.calls[0][0] == name.replace("__", ".")


@pytest.mark.asyncio
async def test_an_action_that_asks_the_user_first_is_answered_as_the_real_engine_answers_it(check: ModuleType):
    model = ScriptedModel(calls("system__power_control", {"action": "shutdown"}), [TextDelta("unused")])

    outcome = await check.Rig(model, settings()).ask("pc band karo")

    assert outcome.calls == [("system.power_control", {"action": "shutdown"})]
    assert "requires your confirmation" in outcome.reply
    assert len(model.requests) == 1  # nothing was run, so there was nothing for the model to word


@pytest.mark.asyncio
async def test_an_action_that_needs_no_question_completes_and_the_model_words_the_simulated_result(check: ModuleType):
    model = ScriptedModel(calls("system__radio_control", {"radio": "wifi", "action": "status"}), [TextDelta("Wi-Fi is on.")])

    outcome = await check.Rig(model, settings()).ask("wifi on hai?")

    assert outcome.reply == "Wi-Fi is on."
    said_to_model = " ".join(m.content for m in model.requests[1].messages)
    assert "Wi-Fi is on." in said_to_model  # the result the model was given is shaped like the real tool's


@pytest.mark.asyncio
async def test_a_model_that_only_talks_is_recorded_as_no_tool_call(check: ModuleType):
    outcome = await check.Rig(ScriptedModel([TextDelta("Namaste!")]), settings()).ask("hello")

    assert outcome.calls == [] and outcome.reply == "Namaste!"


@pytest.mark.asyncio
async def test_turns_never_collide_because_each_gets_its_own_session(check: ModuleType):
    rig = check.Rig(ScriptedModel([TextDelta("a")], [TextDelta("b")], [TextDelta("c")]), settings())

    replies = [(await rig.ask(text)).reply for text in ("one", "two", "three")]

    assert replies == ["a", "b", "c"]


# ==========================================
# The graders read what the tools would read
# ==========================================


def test_the_radio_grader_accepts_any_spelling_the_tool_understands_and_nothing_else(check: ModuleType):
    grade = check.radio("wifi", "off")

    assert grade([("system.radio_control", {"radio": "wifi", "action": "off"})])
    assert grade([("system.radio_control", {"radio": "Wi-Fi", "action": "disable"})])  # the tool reads both as wifi/off
    assert not grade([("system.radio_control", {"radio": "wifi", "action": "on"})])
    assert not grade([("system.radio_control", {"radio": "bluetooth", "action": "off"})])
    assert not grade([("system.power_control", {"action": "off"})])
    assert not grade([])
    assert not grade([("system.radio_control", {"radio": "wifi", "action": "off"})] * 2)  # exactly one call


def test_the_power_grader_reads_cancel_by_any_name(check: ModuleType):
    grade = check.power("cancel")

    assert grade([("system.power_control", {"action": "cancel"})])
    assert grade([("system.power_control", {"action": "abort"})])
    assert not grade([("system.power_control", {"action": "shutdown"})])  # "shutdown roko" read as shutdown
    assert not grade([])


def test_the_screenshot_grader_checks_the_delay_only_when_asked_to(check: ModuleType):
    assert check.screenshot()([("system.screenshot", {})])
    assert check.screenshot()([("system.screenshot", {"delay_seconds": 5})])
    assert check.screenshot(5)([("system.screenshot", {"delay_seconds": 5})])
    assert not check.screenshot(5)([("system.screenshot", {})])
    assert not check.screenshot()([("system.power_control", {"action": "lock"})])


def test_the_general_graders(check: ModuleType):
    assert check.no_call([]) and not check.no_call([("system.screenshot", {})])
    assert check.has("system.volume_control", action="set", value=50)([("system.volume_control", {"action": "set", "value": 50.0})])
    assert not check.has("system.volume_control", value=50)([("system.volume_control", {"value": 40})])
    assert check.has("system.window_control", target="note")([("system.window_control", {"target": "Notepad"})])  # any case, a part
    assert check.any_of_tools("a", "b")([("a", {}), ("b", {})]) and not check.any_of_tools("a")([("b", {})])
    assert check.app("calc")([("system.open_application", {"query": "Calculator"})])


def test_a_value_the_model_was_not_offered_is_flagged(check: ModuleType):
    assert check.spelling_note([("system.power_control", {"action": "lock"})]) == ""
    assert check.spelling_note([("system.radio_control", {"radio": "wifi", "action": "off"})]) == ""
    assert "reboot" in check.spelling_note([("system.power_control", {"action": "reboot"})])
    assert "Wi-Fi" in check.spelling_note([("system.radio_control", {"radio": "Wi-Fi", "action": "off"})])


# ==========================================
# The cases and conversations
# ==========================================


def test_every_case_is_complete_and_no_command_is_listed_twice_in_a_section(check: ModuleType):
    for title, cases in check.SECTIONS:
        texts = [text for _, text, _ in cases]
        assert cases and all(text.strip() for text in texts), title
        assert len(texts) == len(set(texts)), f"{title} lists a command twice"
        assert all(callable(grader) for _, _, grader in cases)
    assert all(text.strip() and callable(grader) for text, grader in check.CONVERSATION)


def test_the_new_tools_are_in_the_single_command_cases_and_the_conversation(check: ModuleType):
    wanted = {"wifi band karo", "bluetooth on karo", "shutdown karo", "screenshot lo", "shutdown roko"}
    single = {text for _, text, _ in check.PC_CONTROL}
    conversation = {text for text, _ in check.CONVERSATION}

    assert wanted <= single
    assert {"wifi band karo", "screenshot lo", "shutdown karo", "shutdown cancel karo", "bluetooth on karo"} <= conversation


def test_the_slip_conversations_are_read_the_way_the_app_reads_history(check: ModuleType):
    from mj.agent.llm_turn import history_for_model

    _, recent = history_for_model([*check.mid_conversation(), check.row("user", "shutdown karo")])
    history, _ = history_for_model([*check.after_a_slip(), check.row("user", "shutdown karo")])

    assert recent and len(recent) <= 5  # what was done recently, summarised for the model
    assert any("waiting for the user to confirm" in line for line in recent)  # the delete that asked, still in the last five
    assert history[-2].role == "assistant" and history[-2].content.endswith("?")  # the slip stays in view: that is the point
    assert not any("Screenshot saved" in message.content for message in history)  # action replies are taken out of it


# ==========================================
# Choosing what to check
# ==========================================


def test_a_local_model_is_checked_first_and_a_cloud_one_only_with_its_key(check: ModuleType):
    local = Settings(_env_file=None, APP_ENV="test", AI_BASE_URL="http://pc:11434/v1")
    with_gemini = Settings(_env_file=None, APP_ENV="test", AI_BASE_URL="http://pc:11434/v1", AI_GEMINI_API_KEY="k")
    only_gemini = Settings(_env_file=None, APP_ENV="test", AI_GEMINI_API_KEY="k", AI_PROVIDER_ORDER="gemini,primary")

    assert check._pick_provider(local, "auto") == "primary"
    assert check._pick_provider(local, "gemini") is None  # no key: nothing to check
    assert check._pick_provider(with_gemini, "gemini") == "gemini"
    assert check._pick_provider(only_gemini, "auto") == "gemini"
    assert check._pick_provider(Settings(_env_file=None, APP_ENV="test"), "auto") is None


def test_with_no_model_set_up_it_says_so_and_fails(check: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setattr(check, "get_settings", lambda: Settings(_env_file=None, APP_ENV="test"))

    status = check.main(["single"])

    assert status == 1
    assert "Nothing to check" in capsys.readouterr().out


# ==========================================
# When there is no one to ask
# ==========================================


class Flaky:
    """Answers or fails per request, in the order given: True answers "ok", False raises as an unreachable endpoint does."""

    def __init__(self, *plan: bool) -> None:
        self.plan = list(plan)

    async def stream_events(self, request: Any, **kwargs: Any):
        if not self.plan.pop(0):
            raise AIEndpointUnreachableException("nobody home")
        yield TextDelta("ok")


@pytest.mark.asyncio
async def test_a_model_that_does_not_answer_the_first_request_stops_the_check_at_once(check: ModuleType):
    with pytest.raises(check.ModelStoppedAnswering):
        await check.Rig(Flaky(False), settings()).warm_up()


@pytest.mark.asyncio
async def test_three_turns_in_a_row_without_an_answer_stop_the_check(check: ModuleType):
    rig = check.Rig(Flaky(True, False, False, False), settings())
    await rig.warm_up()

    assert (await rig.ask("one")).turn is None  # the app would have fallen back to the keyword router
    assert (await rig.ask("two")).turn is None
    with pytest.raises(check.ModelStoppedAnswering):
        await rig.ask("three")


@pytest.mark.asyncio
async def test_a_single_dropped_turn_now_and_then_does_not_stop_it(check: ModuleType):
    rig = check.Rig(Flaky(True, False, False, True, False, False, True), settings())
    await rig.warm_up()

    outcomes = [await rig.ask(text) for text in ("a", "b", "c", "d", "e", "f")]

    assert [o.turn is not None for o in outcomes] == [False, False, True, False, False, True]


def test_with_nobody_listening_it_stops_at_once_and_says_so(check: ModuleType, capsys: pytest.CaptureFixture[str]):
    with socket.socket() as probe:  # a port that was free a moment ago, so nothing is listening on it
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    status = check.main(["single", "--base-url", f"http://127.0.0.1:{port}/v1", "--model", "nobody"])

    output = capsys.readouterr().out
    assert status == 1
    assert "Nothing was checked" in output and "single commands" not in output.lower()


# ==========================================
# Against a real HTTP endpoint (a small fake one)
# ==========================================

KNOWN_COMMANDS = {
    "wifi band karo": ("system__radio_control", {"radio": "wifi", "action": "off"}),
    "screenshot lo": ("system__screenshot", {}),
}


class FakeEndpoint(http.server.BaseHTTPRequestHandler):
    """Just enough of an OpenAI-compatible endpoint (and Ollama's /api/ps) to run the script against, over real HTTP.

    It "chooses" a tool for the two commands in KNOWN_COMMANDS and answers everything else in words, which is
    enough to see the script's whole path work: the health probe, streamed decisions, follow-up wording, prompt sizes.
    """

    def log_message(self, *args: Any) -> None:
        pass

    def _json(self, body: dict[str, Any]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path.endswith("/models"):
            self._json({"data": [{"id": "fake-model"}]})
        elif self.path == "/api/ps":
            self._json({"models": [{"name": "fake-model", "context_length": 4096}]})
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        said = " ".join(str(m.get("content")) for m in body["messages"])
        if not body.get("stream"):  # a prompt-size probe: the usage is what matters
            self._json({"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": len(said) // 4, "completion_tokens": 1}})
            return
        user = next((str(m["content"]) for m in reversed(body["messages"]) if m["role"] == "user"), "")
        call = None if body.get("tool_choice") == "none" else next((c for k, c in KNOWN_COMMANDS.items() if user.startswith(k)), None)
        chunks: list[dict[str, Any]]
        if call:
            fragment = {"index": 0, "id": "call_1", "function": {"name": call[0], "arguments": json.dumps(call[1])}}
            chunks = [{"choices": [{"delta": {"tool_calls": [fragment]}, "finish_reason": None}]},
                      {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}]
        else:
            chunks = [{"choices": [{"delta": {"content": "Namaste! "}, "finish_reason": None}]},
                      {"choices": [{"delta": {"content": "Done."}, "finish_reason": "stop"}]}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def endpoint() -> Any:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeEndpoint)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
    server.server_close()


def run_check(check: ModuleType, endpoint: str, *args: str) -> int:
    return check.main([*args, "--base-url", endpoint, "--model", "fake-model"])


def test_the_script_runs_end_to_end_over_real_http_and_grades_what_the_model_chose(
    check: ModuleType, endpoint: str, capsys: pytest.CaptureFixture[str]
):
    status = run_check(check, endpoint, "single", "--only", "wifi band")

    output = capsys.readouterr().out
    assert "ok   radio      'wifi band karo'" in output  # the model asked for the right tool and the script graded it right
    assert "system.radio_control" in output and '"action": "off"' in output
    assert "=> 1/1" in output and status == 0
    assert "'screenshot lo'" not in output and "'open notepad'" not in output  # only what was asked for was run


def test_a_command_the_model_only_talks_about_is_reported_as_failed(
    check: ModuleType, endpoint: str, capsys: pytest.CaptureFixture[str]
):
    status = run_check(check, endpoint, "single", "--only", "shutdown")

    output = capsys.readouterr().out
    assert "FAIL power      'shutdown karo'" in output  # this fake model only talks about it
    assert "said: Namaste!" in output  # and what it said instead is shown
    assert "ok   question   'shutdown ka matlab kya hai'" in output  # while a question rightly gets no tool
    assert "'screenshot lo'" not in output  # and nothing unrelated was run
    assert status == 1


def test_a_filter_that_matches_nothing_says_so_and_fails(check: ModuleType, endpoint: str, capsys: pytest.CaptureFixture[str]):
    status = run_check(check, endpoint, "single", "--only", "no such command anywhere")

    assert status == 1 and "No command matches" in capsys.readouterr().out


def test_the_prompt_size_check_reads_usage_and_the_loaded_context_from_the_endpoint(
    check: ModuleType, endpoint: str, capsys: pytest.CaptureFixture[str]
):
    status = run_check(check, endpoint, "tokens")

    output = capsys.readouterr().out
    assert status == 0
    assert "prompt tokens" in output and "19 tools" in output  # the whole catalogue goes with every request
    assert "context in use: 4096" in output


def test_the_slip_check_counts_commands_answered_in_words(check: ModuleType, endpoint: str, capsys: pytest.CaptureFixture[str]):
    status = run_check(check, endpoint, "slip", "--samples", "1", "--only", "shutdown")

    output = capsys.readouterr().out
    assert "ASKED INSTEAD OF ACTING: 1 commands x 1 sample(s)" in output
    assert "fresh conversation" in output and "after one slip" in output
    assert "shutdown karo: 1/1" in output  # this fake answers it in words, which is exactly what the check is there to catch
    assert status == 1
