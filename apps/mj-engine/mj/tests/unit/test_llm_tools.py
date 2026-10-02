"""The tool catalogue a model is offered in text chat, and what is done with the calls it returns."""

import json
from typing import Any

import pytest
from pydantic import BaseModel, Field

from mj.agent.llm_tools import (
    LLM_CATALOGUE_BUDGET_CHARS,
    LLM_ENUM_KEEPS_DESCRIPTION,
    LLM_OPTIONAL_TOOL_NAMES,
    LLM_TOOL_NAMES,
    NEVER_FROM_A_MODEL,
    build_llm_tool_specs,
    catalogue_chars,
    compact_json_schema,
    prepare_llm_call,
    resolve_llm_tool_name,
    to_llm_name,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import get_default_tool_registry
from mj.tools.system.files.models import (
    DELETE_OPERATION_SPELLINGS,
    OPERATION_ALIASES,
    FileOperationArgs,
    FileOperationType,
)

# Keywords that are valid JSON Schema but that not every OpenAI-compatible endpoint accepts (Gemini's does not).
UNPORTABLE = {"$ref", "$defs", "definitions", "anyOf", "oneOf", "allOf", "additionalProperties", "format", "default"}


def schema_keywords(node: Any, *, in_properties: bool = False) -> set[str]:
    """Every JSON-Schema keyword used in `node`; the *names* of properties are not keywords."""
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if in_properties:
                found |= schema_keywords(value)  # `key` is a property name, `value` its schema
            else:
                found.add(key)
                found |= schema_keywords(value, in_properties=(key == "properties"))
    elif isinstance(node, list):
        for item in node:
            found |= schema_keywords(item)
    return found


# ==========================================
# The catalogue
# ==========================================


def test_every_offered_tool_is_registered_and_has_a_security_policy():
    """A tool with no policy is denied outright as 'unknown', so offering it would only ever fail."""
    registry = get_default_tool_registry()

    for name in LLM_TOOL_NAMES:
        assert registry.has(name), f"{name} is offered to the model but not registered"
        assert name in DEFAULT_TOOL_POLICIES, f"{name} has no security policy"


def test_the_catalogue_has_one_tool_per_capability_and_no_aliases():
    for alias in ("system.get_volume", "system.set_volume", "system.minimize_window", "system.find_files"):
        assert alias not in LLM_TOOL_NAMES
    assert len(LLM_TOOL_NAMES) == len(set(LLM_TOOL_NAMES))


def test_the_specs_are_in_the_openai_tool_format():
    specs = build_llm_tool_specs(get_default_tool_registry())

    assert [spec["function"]["name"] for spec in specs] == [to_llm_name(n) for n in LLM_TOOL_NAMES]
    for spec in specs:
        assert spec["type"] == "function"
        function = spec["function"]
        assert "." not in function["name"]  # not a legal function name for OpenAI or Gemini
        assert function["description"]
        assert function["parameters"]["type"] == "object"
        assert isinstance(function["parameters"]["properties"], dict)


def test_the_specs_use_only_portable_schema_keywords():
    for spec in build_llm_tool_specs(get_default_tool_registry()):
        used = schema_keywords(spec["function"]["parameters"])
        assert not (used & UNPORTABLE), f"{spec['function']['name']} still uses {used & UNPORTABLE}"


def test_the_whole_catalogue_stays_small_enough_for_a_4k_context_model():
    """Measured: 21 tools are 8,977 chars, about 2,400 tokens of the 4,096 Ollama has loaded.

    The registry as it stands is ~15k tokens. Every tool added here costs the model room for the
    conversation, so raising this limit should be a decision, not a side effect. The limit is
    `LLM_CATALOGUE_BUDGET_CHARS`, which `build_llm_tool_specs` also enforces, so an over-long description
    drops an optional tool rather than the model's room for the conversation.

    What the room is actually for: at 10,146 chars the largest real request was 4,072 prompt tokens
    against a 4,096 context, and `scripts/check_tool_calling.py tokens` warns about exactly that - Ollama
    starts dropping the oldest messages, so a long chat quietly forgets.
    """
    text = json.dumps(build_llm_tool_specs(get_default_tool_registry()), separators=(",", ":"))

    assert len(text) < LLM_CATALOGUE_BUDGET_CHARS, f"{len(text)} chars is over the budget"


def test_the_browser_can_be_acted_on_and_not_only_opened():
    """The reason browser.click and browser.scroll are on offer at all.

    Left out, the system prompt still advertised browser control - the capabilities block says "form
    interaction" is available - and a model told "scroll kro" replied that it could not scroll, which was
    honest about the catalogue it had been given. The backend drives the browser with Playwright, so the
    model does not have to see a page to act on one.
    """
    offered = {name for name in LLM_TOOL_NAMES if name.startswith("browser.")}

    assert {"browser.click", "browser.scroll"} <= offered
    assert {"browser.open", "browser.navigate", "browser.search"} <= offered
    for name in ("browser.click", "browser.scroll"):
        assert resolve_llm_tool_name(to_llm_name(name)) == name
        assert prepare_llm_call(name, {"session_id": "mine", "timeout_ms": 1})[1] == {}  # backend's to set


def test_the_browser_interaction_tools_are_offered_at_the_measured_cost_of_both():
    """They fit, and what they cost is now paid for: the 21-tool catalogue is 8,977 chars against 10,500.

    The 19-tool catalogue before them was 9,648, so the pair is net-free: they were paid for by hiding the
    arguments a small model gets wrong (the browser's own `session_id`/`timeout_ms`, a CSS `selector` it
    would invent, a pixel count the user never gave), by dropping the second and third copies of every
    enum's value list, and by saying in one sentence what `web.search` and `browser.search` are for.
    """
    specs = build_llm_tool_specs(get_default_tool_registry())
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in specs}
    unbounded = build_llm_tool_specs(get_default_tool_registry(), budget_chars=None)

    assert catalogue_chars(specs) == catalogue_chars(unbounded)  # nothing had to be dropped
    assert len(by_name) == len(LLM_TOOL_NAMES)
    assert set(by_name["browser__click"]["properties"]) == {"text"}
    assert by_name["browser__scroll"]["properties"]["direction"]["enum"] == ["down", "up"]
    assert "required" not in by_name["browser__click"]  # "play kro" needs no argument
    assert "required" not in by_name["browser__scroll"]  # "scroll kro" means down, the tool's own default


def test_an_optional_tool_is_dropped_whole_when_the_catalogue_would_not_fit():
    """A description that grows too long costs the optional tool, not the conversation.

    The catalogue is built for a 4k-context model, so the whole `tools` list has to stay inside the budget.
    Enforcing it here rather than only asserting it in a test is what stops an over-long description from
    quietly eating the room the user's own messages need: something has to go, and the order of what can is
    written down in LLM_OPTIONAL_TOOL_NAMES.
    """
    registry = get_default_tool_registry()
    with_everything = build_llm_tool_specs(registry)
    over = catalogue_chars(with_everything) - 1  # one character too small for what the catalogue costs

    trimmed = build_llm_tool_specs(registry, budget_chars=over)
    names = {s["function"]["name"] for s in trimmed}

    assert len(trimmed) == len(with_everything) - 1
    assert "browser__click" not in names  # the first in LLM_OPTIONAL_TOOL_NAMES is the first to go
    assert "browser__scroll" in names
    assert catalogue_chars(trimmed) <= over
    # What text chat cannot do without is never the thing that is dropped.
    assert {"system__open_application", "system__window_control", "web__search"} <= names
    # And a dropped tool is refused, not silently offered with no arguments.
    assert resolve_llm_tool_name("browser__click", LLM_TOOL_NAMES) == "browser.click"


def test_no_optional_tool_is_left_out_at_a_budget_only_the_core_catalogue_needs():
    """The floor: dropping the optional tools is enough, and the core is not cut into."""
    registry = get_default_tool_registry()
    core = [name for name in LLM_TOOL_NAMES if name not in LLM_OPTIONAL_TOOL_NAMES]

    at_the_core_size = build_llm_tool_specs(registry, budget_chars=catalogue_chars(
        build_llm_tool_specs(registry, tuple(core))
    ))

    assert {s["function"]["name"] for s in at_the_core_size} == {to_llm_name(n) for n in core}


def test_the_browser_interaction_descriptions_say_when_and_what_not():
    """The mistake models actually make with a new tool is using it for the wrong thing."""
    descriptions = {
        spec["function"]["name"]: spec["function"]["description"]
        for spec in build_llm_tool_specs(get_default_tool_registry())
    }

    for name in ("browser__click", "browser__scroll"):
        text = descriptions[name]
        assert "already open" in text, f"{name} does not say it acts on the page that is open"
        assert "not for" in text, f"{name} does not say what it is not for"
    # What each is not for is the neighbouring tool the model would otherwise reach for instead.
    assert "browser__navigate" in descriptions["browser__click"]
    assert "web__search" in descriptions["browser__click"]
    assert "browser__navigate" in descriptions["browser__scroll"]
    assert "web__search" in descriptions["browser__scroll"]
    # And the user's own words are what a click is given, since a selector is not on offer.
    assert "words" in descriptions["browser__click"]
    # "roko" in a description is what made 'shutdown roko' work 6 of 6; Hinglish earns its characters.
    assert "scroll kro" in descriptions["browser__scroll"]


def test_a_value_list_is_not_written_twice():
    """The enum is the list. A description that repeats it is a second copy of the same six words.

    The tool's own description used to spell every value out in prose ("Volume action to perform: 'get',
    'set', ..."), and the compact schema then added "One of: get, set, ..." beside the enum - three copies
    of one list, 275 characters of prompt across the catalogue, for a model that already has the values.
    """
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    volume = by_name["system__volume_control"]["properties"]["action"]
    assert volume["enum"] == ["get", "set", "increase", "decrease", "mute", "unmute"]
    keeps = {f"{to_llm_name(tool)}.{argument}" for tool, argument in LLM_ENUM_KEEPS_DESCRIPTION}
    for name, arguments in by_name.items():
        for argument, schema in arguments.get("properties", {}).items():
            if isinstance(schema, dict) and "enum" in schema:
                key = f"{to_llm_name(name)}.{argument}"
                assert "description" not in schema or key in keeps, f"{key} lists its values twice"
    # The two that do keep one say something the values do not, which is the test for keeping it.
    assert "cancel" in by_name["system__power_control"]["properties"]["action"]["description"]
    assert "mute" not in json.dumps(by_name["system__brightness_control"]["properties"]["action"])


def test_a_result_count_is_not_something_the_model_is_offered():
    """The same knob was already hidden on system.system_overview: the user is never asked for a count."""
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    assert "limit" not in by_name["system__search_files"]["properties"]
    assert "limit" not in by_name["system__process_monitor"]["properties"]
    # Hiding it does not stop the tool working: the backend still reads it, it is only not in the prompt.
    assert prepare_llm_call("system.search_files", {"query": "a.pdf", "limit": 5})[1]["limit"] == 5


def test_backend_only_arguments_are_not_shown_to_the_model():
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    for parameters in by_name.values():
        assert not (set(parameters["properties"]) & NEVER_FROM_A_MODEL)
    assert "overwrite_authorized" not in by_name["system__file_operations"]["properties"]
    assert set(by_name["system__window_control"]["properties"]) == {"action", "target", "snap_direction"}
    assert list(by_name["system__get_system_info"]["properties"]) == []


def test_deleting_is_not_offered_through_the_general_file_tool():
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    assert by_name["system__file_operations"]["properties"]["operation"]["enum"] == ["rename", "copy", "move"]
    assert "delete" not in json.dumps(by_name["system__file_operations"]["properties"]["operation"])


def test_the_pc_control_tools_are_offered_with_what_a_model_needs_to_call_them():
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    power = by_name["system__power_control"]
    assert power["required"] == ["action"]
    assert list(power["properties"]) == ["action"]  # the countdown length is not the model's to choose
    assert power["properties"]["action"]["enum"] == ["lock", "sleep", "hibernate", "sign_out", "restart", "shutdown", "cancel"]

    radio = by_name["system__radio_control"]
    assert set(radio["required"]) == {"radio", "action"}
    assert radio["properties"]["radio"]["enum"] == ["wifi", "bluetooth"]
    assert radio["properties"]["action"]["enum"] == ["on", "off", "status"]

    screenshot = by_name["system__screenshot"]
    assert "required" not in screenshot  # a plain "screenshot lo" needs no argument
    assert (screenshot["properties"]["delay_seconds"]["minimum"], screenshot["properties"]["delay_seconds"]["maximum"]) == (0, 10)


def test_calls_for_the_pc_control_tools_resolve_and_keep_their_arguments():
    for name in ("system__power_control", "system__radio_control", "system__screenshot"):
        assert resolve_llm_tool_name(name) == name.replace("__", ".")

    assert prepare_llm_call("system.power_control", {"action": "shutdown", "confirmation_id": "forged"}) == (
        "system.power_control",
        {"action": "shutdown"},  # an approval is never something a model can supply
    )
    assert prepare_llm_call("system.radio_control", {"radio": "wifi", "action": "off"}) == (
        "system.radio_control",
        {"radio": "wifi", "action": "off"},
    )


def test_the_guidance_only_names_tools_the_model_is_offered():
    """A tool named in the instructions but missing from the catalogue sends the model after something it cannot call."""
    import re

    from mj.agent.llm_turn import TOOL_USE_GUIDANCE, TURN_REMINDER

    offered = {to_llm_name(name) for name in LLM_TOOL_NAMES}
    mentioned = set(re.findall(r"(?:system|browser|web)__\w+", TOOL_USE_GUIDANCE))

    assert mentioned and mentioned <= offered, f"named but not offered: {mentioned - offered}"
    assert {"system__radio_control", "system__power_control"} <= mentioned
    assert "Wi-Fi, Bluetooth, screenshots" not in TOOL_USE_GUIDANCE, "these can be done now; the guidance says they cannot"
    # The reminder goes on the message being answered and names tools too, so it is held to the same rule.
    reminded = set(re.findall(r"(?:system|browser|web)__\w+", TURN_REMINDER))
    assert reminded and reminded <= offered, f"named but not offered: {reminded - offered}"


def test_the_guidance_points_at_the_browser_tools_that_act_on_an_open_page():
    """Otherwise the catalogue carries two tools and nothing says what they are for."""
    from mj.agent.llm_turn import TOOL_USE_GUIDANCE

    assert "browser__click" in TOOL_USE_GUIDANCE
    assert "browser__scroll" in TOOL_USE_GUIDANCE


def test_arguments_a_model_must_not_leave_out_are_required():
    by_name = {s["function"]["name"]: s["function"]["parameters"] for s in build_llm_tool_specs(get_default_tool_registry())}

    assert by_name["system__open_application"]["required"] == ["query"]
    assert "action" in by_name["system__volume_control"]["required"]
    assert set(by_name["system__file_operations"]["required"]) == {"operation", "source"}


def test_descriptions_name_other_tools_the_way_the_model_sees_them():
    """The model is offered `system__window_control`; a description that says `system.window_control` points at nothing."""
    descriptions = {
        spec["function"]["name"]: spec["function"]["description"]
        for spec in build_llm_tool_specs(get_default_tool_registry())
    }

    assert "system__window_control" in descriptions["system__open_application"]
    everything = " ".join(descriptions.values())
    for dotted in LLM_TOOL_NAMES:
        assert dotted not in everything, f"{dotted} appears with a dot in a description"


def test_the_two_search_tools_stay_distinguishable():
    """They are asked for with the same words, so their descriptions are the only thing telling them apart.

    `web.search` answers with text and no window; `browser.search` types into the window the user is
    looking at. If the two ever read the same, the model is being asked to guess between two tools that
    look identical in the prompt - so this is asserted rather than trusted.
    """
    descriptions = {
        spec["function"]["name"]: spec["function"]["description"]
        for spec in build_llm_tool_specs(get_default_tool_registry())
    }
    web, browser = descriptions["web__search"], descriptions["browser__search"]

    assert web != browser
    assert "without opening a window" in web
    assert "the browser window" in browser
    # Neither has to name the other, and the pair must not creep back towards what it used to cost.
    assert len(web) + len(browser) < 400, f"the pair costs {len(web) + len(browser)} chars again"


def test_a_tool_missing_from_the_registry_is_skipped_not_fatal():
    class Empty:
        def get(self, name):
            return None

    assert build_llm_tool_specs(Empty()) == []  # type: ignore[arg-type]


# ==========================================
# Which name a model means
# ==========================================


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("system__volume_control", "system.volume_control"),
        ("system.volume_control", "system.volume_control"),  # the dotted form the model saw in a description
        ("  web__search ", "web.search"),
        ("browser__navigate", "browser.navigate"),
    ],
)
def test_a_tool_the_model_may_call_resolves(given: str, expected: str):
    assert resolve_llm_tool_name(given) == expected


@pytest.mark.parametrize(
    "given",
    [
        "system__get_volume",  # an alias: real, registered, and deliberately not on offer
        "system__clear_chat",
        "browser__type",  # real and registered, but not on offer: a search box is not typed into here
        "browser__read_page",  # not even in the default registry
        "system__format_disk",  # invented
        "",
        "volume_control",
        "../etc/passwd",
    ],
)
def test_a_tool_it_may_not_call_does_not_resolve(given: str):
    assert resolve_llm_tool_name(given) is None


# ==========================================
# What is run for a model's call
# ==========================================


def test_backend_only_arguments_are_stripped_from_a_call():
    name, args = prepare_llm_call(
        "system.file_operations",
        {
            "operation": "copy",
            "source": "a.txt",
            "destination": "b",
            "overwrite_authorized": True,
            "force": True,
            "dry_run": True,
            "metadata": {"x": 1},
        },
    )

    assert name == "system.file_operations"
    assert args == {"operation": "copy", "source": "a.txt", "destination": "b"}


def test_nulls_are_dropped_because_they_mean_not_given():
    _, args = prepare_llm_call("system.volume_control", {"action": "mute", "value": None})

    assert args == {"action": "mute"}


@pytest.mark.parametrize("word", sorted(DELETE_OPERATION_SPELLINGS))
def test_every_destructive_spelling_the_file_tool_accepts_reaches_the_confirming_tool(word: str):
    """Walk the tool's own alias map rather than a list of our own.

    This used to check five hand-written spellings against a hand-written set of five, and the tool accepts
    eight: `hatao`, `mitao` and `khatam` reach DELETE exactly as `delete` does and were not rerouted. Two
    lists that both contain `delete` look right while one of them is short. Deriving the expectation from
    the map is what makes a new destructive spelling fail here instead of passing quietly.
    """
    name, args = prepare_llm_call("system.file_operations", {"operation": word, "source": "C:/x/report.txt"})

    assert name == "system.delete_file", f"'{word}' was not rerouted to the tool that asks the user first"
    assert args == {"source": "C:/x/report.txt"}


@pytest.mark.parametrize("word", ["DELETE", " del ", "Delete", "  remove  "])
def test_a_delete_spelled_differently_is_still_sent_to_the_confirming_tool(word: str):
    name, _ = prepare_llm_call("system.file_operations", {"operation": word, "source": "C:/x/report.txt"})

    assert name == "system.delete_file"


@pytest.mark.parametrize("shape", ["member", "model_dump", "model_dump_json"])
def test_a_delete_is_rerouted_however_the_operation_arrives(shape: str):
    """The same two shapes the permission engine has to read, so the two cannot drift apart again.

    `operation` reaches here as whatever the caller holds: the string a model sent, or the enum member
    anything that validated it first left behind. Reading only `str(...)` matched the first and skipped the
    second, since `str(FileOperationType.DELETE)` is `'FileOperationType.DELETE'` on Python 3.12.
    """
    args = FileOperationArgs(operation="delete", source="C:/x/report.txt")
    operation: Any = {
        "member": lambda: args.operation,
        "model_dump": lambda: args.model_dump()["operation"],
        "model_dump_json": lambda: args.model_dump(mode="json")["operation"],
    }[shape]()

    name, _ = prepare_llm_call("system.file_operations", {"operation": operation, "source": "C:/x/report.txt"})

    assert name == "system.delete_file", f"a delete arriving as {shape} was not rerouted"


@pytest.mark.parametrize("spelling", sorted(a for a, op in OPERATION_ALIASES.items() if op is not FileOperationType.DELETE))
def test_the_operations_that_keep_their_data_stay_on_the_general_file_tool(spelling: str):
    """The other half: deriving the destructive set must not reroute a rename, a copy or a move."""
    name, args = prepare_llm_call(
        "system.file_operations", {"operation": spelling, "source": "C:/x/a.txt", "destination": "C:/x/b.txt"}
    )

    assert name == "system.file_operations", f"'{spelling}' was rerouted to the delete tool"
    assert args["operation"] == spelling


def test_a_delete_with_no_source_keeps_no_arguments():
    assert prepare_llm_call("system.file_operations", {"operation": "delete"}) == ("system.delete_file", {})


def test_an_ordinary_call_passes_through_unchanged():
    assert prepare_llm_call("system.open_application", {"query": "notepad"}) == (
        "system.open_application",
        {"query": "notepad"},
    )


# ==========================================
# Flattening a schema
# ==========================================


def test_references_are_inlined_and_the_definitions_dropped():
    from enum import Enum

    class Mode(str, Enum):
        A = "a"
        B = "b"

    class Args(BaseModel):
        mode: Mode = Field(default=Mode.A, description="Which mode")
        other: Mode | None = None

    schema = compact_json_schema(Args.model_json_schema())

    assert schema["properties"]["mode"] == {"type": "string", "enum": ["a", "b"], "description": "Which mode"}
    assert schema["properties"]["other"]["enum"] == ["a", "b"]
    assert not (schema_keywords(schema) & UNPORTABLE)


def test_optional_becomes_the_plain_type_and_stays_optional():
    class Args(BaseModel):
        name: str
        limit: int | None = Field(default=None, description="How many", ge=1, le=9)

    schema = compact_json_schema(Args.model_json_schema())

    assert schema["properties"]["limit"] == {"type": "integer", "description": "How many", "minimum": 1, "maximum": 9}
    assert schema["required"] == ["name"]


def test_a_union_of_real_types_keeps_the_first():
    class Args(BaseModel):
        target: str | int | None = Field(default=None, description="Window name or handle")

    schema = compact_json_schema(Args.model_json_schema())

    assert schema["properties"]["target"] == {"type": "string", "description": "Window name or handle"}


def test_a_property_named_like_a_keyword_survives():
    class Args(BaseModel):
        title: str = Field(default="", description="Window title")
        default: str = Field(default="", description="A value")
        format: str = ""

    schema = compact_json_schema(Args.model_json_schema())

    assert set(schema["properties"]) == {"title", "default", "format"}
    assert schema["properties"]["title"]["description"] == "Window title"


def test_nested_objects_and_lists_are_flattened_too():
    class Item(BaseModel):
        label: str = "x"

    class Args(BaseModel):
        items: list[Item] = Field(default_factory=list)

    schema = compact_json_schema(Args.model_json_schema())

    assert schema["properties"]["items"]["type"] == "array"
    assert schema["properties"]["items"]["items"]["properties"]["label"] == {"type": "string"}
    assert not (schema_keywords(schema) & UNPORTABLE)


def test_a_recursive_type_does_not_loop():
    class Node(BaseModel):
        name: str
        child: "Node | None" = None

    schema = compact_json_schema(Node.model_json_schema())

    assert schema["properties"]["name"] == {"type": "string"}  # and it returned at all


def test_an_unresolvable_reference_is_dropped_quietly():
    assert compact_json_schema({"type": "object", "properties": {"a": {"$ref": "#/$defs/Nope"}}}) == {
        "type": "object",
        "properties": {"a": {}},
    }


def test_the_power_tool_description_says_how_cancel_is_spoken():
    """Without it "shutdown roko" (stop the shutdown) was read as "shutdown" in 0 of 6 tries; with it, 6 of 6."""
    descriptions = {s["function"]["name"]: s["function"]["description"] for s in build_llm_tool_specs(get_default_tool_registry())}

    assert "roko" in descriptions["system__power_control"]
