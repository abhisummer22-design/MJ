"""The tools an LLM may call from text chat, in the compact form function calling needs.

The registry holds around 50 tools, but most are aliases of a few (`system.get_volume` and `system.set_volume`
are `system.volume_control` with the action fixed; eleven window tools share one schema). Offering all
of them costs ~15k tokens per request, which a 4k-context local model cannot even hold, and gives the
model twelve near-identical ways to say "minimize". So the model is offered one tool per capability,
with its schema flattened: Pydantic's `$ref`/`$defs`/`anyOf`/`title`/`default` output is valid JSON
Schema but not every endpoint that speaks the OpenAI protocol accepts all of it (Gemini's is picky).

Only what is listed in `LLM_TOOL_NAMES` can be executed from a model's call, however the model spells
it: a name that is not on the list is refused, which is what keeps a hallucinated or aliased tool from
running. And a model never gets to set the arguments that exist for the backend's own use (the
overwrite-authorised flag, dry-run, force, the browser's session id and timeout): `prepare_llm_call`
strips them.

A tool is left out of that list for being an alias, not for being hard to call. Clicking and scrolling are
in it: the backend drives the browser with Playwright, so the model does not have to see a page to act on
one, and a system prompt that advertises browser control a model has no tool for is a prompt that has to be
wrong. The whole list is kept inside `LLM_CATALOGUE_BUDGET_CHARS`, over which the optional tools are
dropped rather than the model's context.
"""

from __future__ import annotations

import json
from typing import Any

from mj.tools.registry import ToolRegistry
from mj.tools.system.files.models import is_destructive_operation

LLM_TOOL_NAMES: tuple[str, ...] = (
    "system.open_application",
    "system.open_system_location",
    "system.search_files",
    "system.create_folder",
    "system.file_operations",
    "system.delete_file",
    "system.volume_control",
    "system.brightness_control",
    "system.process_monitor",
    "system.system_overview",
    "system.get_system_info",
    "system.window_control",
    "system.power_control",
    "system.radio_control",
    "system.screenshot",
    "web.search",
    "browser.open",
    "browser.navigate",
    "browser.search",
    "browser.click",
    "browser.scroll",
)
"""One tool per capability: everything else in the registry is an alias.

`browser.click` and `browser.scroll` are here because the backend drives the browser with Playwright, so the
model does not have to be able to see a page to act on one. Leaving them out was a promise the prompt could not
keep: the capabilities block advertised "form interaction" as available, and a model told "scroll kro" replied
that it could not scroll - truthfully, with the catalogue it had been given.
"""

_LLM_NAME_SEP = "__"
"""Function names may not contain '.', so `system.volume_control` goes out as `system__volume_control`."""

# Wording written for the model rather than for a developer reading the registry. Where a tool is missing
# here its own description is used, and where it is present it says what NOT to use the tool for, which is
# the mistake models actually make (opening a folder with the app launcher, for instance).
LLM_TOOL_DESCRIPTIONS: dict[str, str] = {
    "system.open_application": (
        "Launch a desktop program by name, e.g. Notepad, Chrome, Calculator, VS Code, Spotify. Opening only: "
        "to close one use system.window_control, for a folder use system.open_system_location, and for a "
        "website such as YouTube or Gmail use browser.navigate."
    ),
    "system.open_system_location": (
        "Open a folder or drive in File Explorer: Downloads, Desktop, Documents, Pictures, This PC, "
        "a drive such as D:, or a full path."
    ),
    "system.search_files": (
        "Find files or folders by name or extension in a location, e.g. report.pdf, or every PDF in Downloads."
    ),
    "system.file_operations": (
        "Rename, copy or move a file or folder: give the operation, the source and the destination. "
        "To delete, use system.delete_file instead."
    ),
    "system.delete_file": (
        "Delete a file or an empty folder. The user is always asked to confirm before anything is deleted."
    ),
    "system.volume_control": "Get, set (0-100), raise, lower, mute or unmute the PC's master volume.",
    "system.brightness_control": "Get, set (0-100), raise or lower the screen brightness.",
    "system.process_monitor": (
        "Inspect running processes: list them, find one by name, show the top CPU or memory users, or count them."
    ),
    "system.system_overview": "Current CPU, RAM, disk and health of this PC, like Task Manager.",
    "system.get_system_info": "Fixed facts about this PC: operating system, CPU model, platform.",
    "system.window_control": (
        "Manage open windows: list, find, focus, minimize, maximize, restore, snap left/right, or CLOSE an "
        "app or window (band karo, close, quit, exit). Give the app or window name as the target."
    ),
    "system.power_control": (
        "Lock the screen, sleep, hibernate, sign out, restart or shut down the PC, or cancel a pending "
        "shutdown (cancel karo, roko, mat karo). Restart, shutdown and sign out always ask the user to "
        "confirm first."
    ),
    "system.radio_control": (
        "Turn Wi-Fi or Bluetooth on or off, or check whether it is on. Turning one off asks the user to "
        "confirm first."
    ),
    "system.screenshot": "Take a screenshot of the whole screen, saved as a PNG in Pictures/Screenshots.",
    "browser.navigate": (
        "Open a website in the browser from its URL. Use it for YouTube, Gmail, Google or any site the user "
        "asks to open, e.g. https://www.youtube.com."
    ),
    "browser.click": (
        "Click something on the page that is already open - a play button, a result, a link, a menu item - "
        "using the user's own words for it. It is not for opening a site (browser__navigate) or for "
        "searching (web__search)."
    ),
    "browser.scroll": (
        "Scroll the page that is already open, down or up ('scroll kro'), to reach what is off screen. It "
        "is not for another site (browser__navigate) or a web search (web__search)."
    ),
    # `web.search` and `browser.search` are asked for with the same words - "search for X" - and together
    # they cost more prompt than the two browser tools above put together: 1,289 chars for two
    # capabilities. What the model actually has to tell apart is one thing, whether the results come back
    # as text in the chat or are typed into the browser window the user is looking at, and that is all
    # these two say now.
    #
    # The two are kept separate rather than merged. Merging them into one tool with a flag was considered
    # and rejected: it does not save more than this, and it asks a small model to set a boolean instead of
    # choosing a name, which is the class of change that shows up as a wrong tool rather than a slow one.
    # The distinction is also what the everyday commands depend on - "google par python tutorial search
    # karo" wants a text answer, "arijit singh ka gaana youtube par chalao" does not.
    "web.search": (
        "Search the web and answer from the results, without opening a window. For anything current: news, "
        "prices, versions, weather, scores."
    ),
    "browser.search": (
        "Search inside the browser window the user is looking at (Google, YouTube, DuckDuckGo, Bing). Use "
        "it when they want to see or keep the results."
    ),
}

# Arguments left out of what the model is shown: aliases of another argument, backend-internal switches, and
# rarely useful filters. Each one costs prompt tokens and is one more thing for a small model to get wrong.
# `limit` is the same "how many results to print" knob already hidden on system.system_overview: the model is
# never asked for a count, and showing it only invites a number the user never gave.
#
# Where the tool's own argument description is longer than the argument's name needs, it is replaced below
# rather than left in: `file_operations.destination` still told the model the value was "omitted for
# delete", which stopped being true the moment `delete` was taken out of that tool's enum, and a wrong
# instruction costs more prompt than a missing one.
LLM_ARG_DESCRIPTIONS: dict[tuple[str, str], str] = {
    ("system.file_operations", "destination"): "Destination path, new name, or folder.",
}
LLM_HIDDEN_ARGS: dict[str, frozenset[str]] = {
    "system.open_application": frozenset({"application_id", "application", "application_name"}),
    "system.open_system_location": frozenset({"path", "location"}),
    "system.search_files": frozenset(
        {"path", "created_after", "created_before", "modified_after", "modified_before", "limit"}
    ),
    "system.file_operations": frozenset({"force", "overwrite_authorized", "dry_run", "metadata"}),
    "system.delete_file": frozenset({"dry_run"}),
    "system.process_monitor": frozenset({"sort_by", "pid", "limit"}),
    "system.system_overview": frozenset({"top_process_limit", "include_processes", "include_disk"}),
    "system.get_system_info": frozenset({"include_hardware"}),
    "system.window_control": frozenset(
        {
            "title",
            "hwnd",
            "handle",
            "process_name",
            "application_name",
            "visible_only",
            "x",
            "y",
            "width",
            "height",
            "force",
        }
    ),
    "system.power_control": frozenset({"delay_seconds"}),
    # `max_results` goes with the rest: the user is never asked how many results to print, so a number
    # the model chose itself is a number nobody asked for. The backend still reads it.
    "web.search": frozenset({"safe_search", "domain_restriction", "language", "region", "max_results"}),
    "browser.open": frozenset({"session_id", "timeout_ms"}),
    "browser.navigate": frozenset({"session_id", "timeout_ms"}),
    "browser.search": frozenset({"session_id", "timeout_ms"}),
    # `selector` and `pixels` go too, and not only to save room. The provider tries `selector` first and clicks
    # whatever it matches, so a small model inventing "#play-button" can click the wrong element; `text` is
    # resolved by button role, link role and visible text instead, which the user's own words satisfy. And a
    # pixel count for "scroll kro" is a number the user never gave and the backend clamps to 50-5000 anyway.
    "browser.click": frozenset({"selector", "session_id", "timeout_ms"}),
    "browser.scroll": frozenset({"pixels", "session_id", "timeout_ms"}),
}

# Values the model may choose from, narrower than what the tool itself accepts. The tool's own
# description is dropped in favour of these: it spelled out every value it accepts ("Volume action to
# perform: 'get', 'set', ..."), which is the same list twice, once in prose and once here. The `enum` is
# the one copy, and no `description` is added beside it - "One of: get, set, ..." is the third copy of the
# same list, and on a 4k-context model 275 characters is a few turns of the user's own conversation.
LLM_ENUM_LIMITS: dict[tuple[str, str], tuple[str, ...]] = {
    ("system.file_operations", "operation"): ("rename", "copy", "move"),
    ("system.volume_control", "action"): ("get", "set", "increase", "decrease", "mute", "unmute"),
    ("system.brightness_control", "action"): ("get", "set", "increase", "decrease"),
    ("system.process_monitor", "action"): ("list", "top_cpu", "top_memory", "find", "count"),
    ("system.search_files", "file_type"): ("file", "folder", "both"),
    ("system.window_control", "action"): (
        "list",
        "active",
        "find",
        "focus",
        "minimize",
        "maximize",
        "restore",
        "close",
        "snap",
    ),
    ("browser.scroll", "direction"): ("down", "up"),
}

LLM_ENUM_KEEPS_DESCRIPTION: frozenset[tuple[str, str]] = frozenset(
    {("system.power_control", "action"), ("system.radio_control", "action")}
)
"""The only enums whose description says something the values do not.

Everything else that carries an `enum` has its description dropped. Most of those descriptions are the
same list a second time in prose - "Snap position: 'left', 'right', 'top'..." beside an enum that already
lists left, right, top - and a tool that says "cancel stops a shutdown that is counting down" is worth
its characters, because taking the values out would leave nothing behind.
"""

# Arguments the model must supply even though the tool can fall back on a default: leaving them out
# ("volume kam karo" with no action) would silently do the tool's default, which is rarely what was meant.
LLM_REQUIRED_ARGS: dict[str, tuple[str, ...]] = {
    "system.open_application": ("query",),
    "system.open_system_location": ("target",),
    "system.volume_control": ("action",),
    "system.brightness_control": ("action",),
    "system.process_monitor": ("action",),
    "system.system_overview": ("action",),
    "system.window_control": ("action",),
}

NEVER_FROM_A_MODEL: frozenset[str] = frozenset(
    {"overwrite_authorized", "force", "dry_run", "metadata", "session_id", "timeout_ms", "confirmation_id"}
)
"""Arguments that are the backend's to set. A model that supplies one anyway has it stripped."""

LLM_CATALOGUE_BUDGET_CHARS = 10_500
"""The whole `tools` list, as JSON, has to fit beside the conversation in a 4k-context model.

This is the number `test_the_whole_catalogue_stays_small_enough_for_a_4k_context_model` asserts, and
`build_llm_tool_specs` enforces it: it is the guard, not the test, so a description that grows too long
drops the optional tools instead of quietly eating the user's context.
"""

LLM_OPTIONAL_TOOL_NAMES: tuple[str, ...] = ("browser.click", "browser.scroll")
"""What may be left out when the catalogue is over budget, most droppable first.

Everything else in `LLM_TOOL_NAMES` is what text chat cannot do without, so it is never dropped. These two
are extra ways to act on a page that is already open: without them the model answers "I cannot scroll that"
where a user asked it to, and the cost of that is higher than the cost of a shortened description. They
are ordered by how much the system misses without them, which is why dropping is from the front.
"""

# JSON Schema keywords that describe a value's shape and that every OpenAI-compatible endpoint accepts.
_KEPT_KEYWORDS = frozenset(
    {
        "type",
        "description",
        "enum",
        "items",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "pattern",
    }
)


def to_llm_name(mj_name: str) -> str:
    """`system.volume_control` -> `system__volume_control`."""
    return mj_name.replace(".", _LLM_NAME_SEP)


def resolve_llm_tool_name(name: str, allowed: tuple[str, ...] = LLM_TOOL_NAMES) -> str | None:
    """The MJ tool a model's function name refers to, or None if it is not one it may call.

    Models sometimes hand back the dotted form they saw in the prompt rather than the underscored one they
    were offered, so both are accepted. Nothing outside `allowed` ever resolves.
    """
    cleaned = (name or "").strip()
    for candidate in (cleaned, cleaned.replace(_LLM_NAME_SEP, ".")):
        if candidate in allowed:
            return candidate
    return None


def prepare_llm_call(mj_name: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The tool and arguments to actually run for a model's call.

    Strips what a model may not set, drops nulls (a model's way of saying "not given"), and sends a delete
    that arrived through the general file tool to the one whose policy asks the user first.

    "A delete" is decided by the file tool's own alias map (`is_destructive_operation`), not by a list kept
    here. That list was a fourth hand-written copy of the same question and it was the shortest: it had
    five spellings where the tool accepts eight, so `hatao`, `mitao` and `khatam` - which reach DELETE
    exactly as `delete` does - were not rerouted. Nothing caught them; `mj.security.risk` escalated them to
    the confirmed-delete policy on its own. A copy that is a subset of the truth is the one that drifts
    quietly, because the longer list keeps the shorter one looking right.
    """
    cleaned = {key: value for key, value in arguments.items() if key not in NEVER_FROM_A_MODEL and value is not None}
    if mj_name == "system.file_operations" and is_destructive_operation(cleaned.get("operation")):
        source = cleaned.get("source")
        return "system.delete_file", ({"source": source} if source else {})
    return mj_name, cleaned


def compact_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Flatten a Pydantic-generated JSON Schema into the plain subset every endpoint accepts.

    References are inlined and dropped from the output; `Optional[X]` becomes `X` (an argument left out
    is how a model says "none"); a union of real types keeps its first; and `title`, `default`, `format`
    and `additionalProperties` are removed. Property *names* are never treated as keywords, so a tool
    with an argument called `default` or `title` keeps it.
    """
    definitions = schema.get("$defs") or schema.get("definitions") or {}
    return _compact_node(schema, definitions, seen=())


def _compact_node(node: Any, definitions: dict[str, Any], seen: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}

    if "$ref" in node:
        name = str(node["$ref"]).rsplit("/", 1)[-1]
        outer = _compact_node({k: v for k, v in node.items() if k != "$ref"}, definitions, seen)
        target = definitions.get(name)
        if target is None or name in seen:  # unresolvable or recursive: say what is known rather than loop
            return outer
        # Words written on the property win over the referenced type's own description.
        return {**_compact_node(target, definitions, (*seen, name)), **outer}

    if isinstance(node.get("allOf"), list) and len(node["allOf"]) == 1:
        inner = _compact_node(node["allOf"][0], definitions, seen)
        rest = _compact_node({k: v for k, v in node.items() if k != "allOf"}, definitions, seen)
        return {**inner, **rest}

    for union_key in ("anyOf", "oneOf"):
        if isinstance(node.get(union_key), list):
            options = [
                _compact_node(option, definitions, seen)
                for option in node[union_key]
                if not (isinstance(option, dict) and option.get("type") == "null")
            ]
            options = [option for option in options if option]
            rest = _compact_node({k: v for k, v in node.items() if k != union_key}, definitions, seen)
            return {**options[0], **rest} if options else rest

    compacted: dict[str, Any] = {}
    for key, value in node.items():
        if key in _KEPT_KEYWORDS:
            compacted[key] = _compact_node(value, definitions, seen) if key == "items" else value
    if isinstance(node.get("properties"), dict):
        compacted["type"] = compacted.get("type", "object")
        compacted["properties"] = {
            prop_name: _compact_node(prop_schema, definitions, seen)
            for prop_name, prop_schema in node["properties"].items()
        }
        required = [name for name in node.get("required", []) if name in compacted["properties"]]
        if required:
            compacted["required"] = required
    return compacted


def _llm_parameters(name: str, args_schema: Any) -> dict[str, Any]:
    """The `parameters` object the model is shown for one tool."""
    schema = compact_json_schema(args_schema.model_json_schema())
    schema.pop("description", None)  # "Schema for system.x arguments." helps nobody
    properties: dict[str, Any] = schema.setdefault("properties", {})
    schema.setdefault("type", "object")

    for hidden in LLM_HIDDEN_ARGS.get(name, ()):
        properties.pop(hidden, None)
    for (tool_name, argument), text in LLM_ARG_DESCRIPTIONS.items():
        if tool_name == name and argument in properties:
            properties[argument] = {**properties[argument], "description": text}
    for (tool_name, argument), values in LLM_ENUM_LIMITS.items():
        if tool_name == name and argument in properties:
            # The enum, and nothing else: the values are the list, and a description that repeats them
            # spends prompt on a second copy of what the model has already been handed.
            properties[argument] = {"type": "string", "enum": list(values)}
    for argument, argument_schema in list(properties.items()):
        # Same rule for the enums that come from the tool's own schema rather than from the table above.
        # A new dict rather than `pop`: Pydantic caches `model_json_schema()`, so the objects in here are
        # the cache's own, and editing one in place strips that description off for the whole process.
        if isinstance(argument_schema, dict) and "enum" in argument_schema and (
            name, argument
        ) not in LLM_ENUM_KEEPS_DESCRIPTION:
            properties[argument] = {key: value for key, value in argument_schema.items() if key != "description"}

    required = [arg for arg in schema.get("required", []) if arg in properties]
    required += [arg for arg in LLM_REQUIRED_ARGS.get(name, ()) if arg in properties and arg not in required]
    if required:
        schema["required"] = required
    else:
        schema.pop("required", None)
    return schema


def _described(name: str, fallback: str) -> str:
    """The description shown for a tool, with every tool it mentions spelled the way the model sees it."""
    text = LLM_TOOL_DESCRIPTIONS.get(name, fallback)
    # Longest first, so `system.open_system_location` is never half-replaced by a shorter name inside it.
    for known in sorted(LLM_TOOL_NAMES, key=len, reverse=True):
        text = text.replace(known, to_llm_name(known))
    return text


def catalogue_chars(specs: list[dict[str, Any]]) -> int:
    """How many characters of prompt the whole `tools` list costs, measured the way the budget is."""
    return len(json.dumps(specs, separators=(",", ":")))


def _tool_spec(registry: ToolRegistry, name: str) -> dict[str, Any] | None:
    """One tool in the OpenAI function format, or None if this build has not registered it."""
    tool = registry.get(name)
    if tool is None:
        return None
    return {
        "type": "function",
        "function": {
            "name": to_llm_name(name),
            "description": _described(name, tool.description),
            "parameters": _llm_parameters(name, tool.args_schema),
        },
    }


def build_llm_tool_specs(
    registry: ToolRegistry,
    names: tuple[str, ...] = LLM_TOOL_NAMES,
    *,
    budget_chars: int | None = LLM_CATALOGUE_BUDGET_CHARS,
) -> list[dict[str, Any]]:
    """The OpenAI-style `tools` list for the named tools, skipping any this build has not registered.

    While the whole list is longer than `budget_chars`, the optional tools in `LLM_OPTIONAL_TOOL_NAMES` are
    dropped one at a time, in that order, and what is left is what the model is offered. The core list is
    never dropped, so an over-long description in it has to be shortened by a person rather than taken out
    of the prompt at random. Pass `budget_chars=None` to build the list unbounded.
    """
    specs: dict[str, dict[str, Any]] = {}
    for name in names:
        spec = _tool_spec(registry, name)
        if spec is not None:
            specs[name] = spec

    droppable = [name for name in LLM_OPTIONAL_TOOL_NAMES if name in specs]
    while droppable and budget_chars is not None and catalogue_chars(list(specs.values())) > budget_chars:
        del specs[droppable.pop(0)]
    return list(specs.values())
