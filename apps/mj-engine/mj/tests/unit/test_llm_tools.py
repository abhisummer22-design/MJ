"""The tool catalogue a model is offered in text chat, and what is done with the calls it returns."""

import json
from typing import Any

import pytest
from pydantic import BaseModel, Field

from mj.agent.llm_tools import (
    LLM_TOOL_NAMES,
    NEVER_FROM_A_MODEL,
    build_llm_tool_specs,
    compact_json_schema,
    prepare_llm_call,
    resolve_llm_tool_name,
    to_llm_name,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import get_default_tool_registry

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
    """Measured at ~2k tokens for the first 16 tools (8 chars per 2 tokens or so); 19 tools are ~9.7k chars.

    The registry as it stands is ~15k tokens. Every tool added here costs the model room for the conversation,
    so raising this limit should be a decision, not a side effect.
    """
    text = json.dumps(build_llm_tool_specs(get_default_tool_registry()), separators=(",", ":"))

    assert len(text) < 10_500, f"{len(text)} chars is over the budget"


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

    from mj.agent.llm_turn import TOOL_USE_GUIDANCE

    offered = {to_llm_name(name) for name in LLM_TOOL_NAMES}
    mentioned = set(re.findall(r"(?:system|browser|web)__\w+", TOOL_USE_GUIDANCE))

    assert mentioned and mentioned <= offered, f"named but not offered: {mentioned - offered}"
    assert {"system__radio_control", "system__power_control"} <= mentioned
    assert "Wi-Fi, Bluetooth, screenshots" not in TOOL_USE_GUIDANCE, "these can be done now; the guidance says they cannot"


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
    assert "browser__search" in descriptions["web__search"]  # the registry's own wording, converted
    everything = " ".join(descriptions.values())
    for dotted in LLM_TOOL_NAMES:
        assert dotted not in everything, f"{dotted} appears with a dot in a description"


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
        "browser__click",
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


@pytest.mark.parametrize("word", ["delete", "DELETE", " del ", "remove", "erase"])
def test_a_delete_through_the_general_file_tool_is_sent_to_the_confirming_tool(word: str):
    name, args = prepare_llm_call("system.file_operations", {"operation": word, "source": "C:/x/report.txt"})

    assert name == "system.delete_file"
    assert args == {"source": "C:/x/report.txt"}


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
