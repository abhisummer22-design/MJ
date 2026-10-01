"""Converts MJ's registered tools into Gemini Live function declarations.

Verified live against the real Live API: Pydantic's own `model_json_schema()` output
(including `$defs`/`$ref` for nested enums, and `anyOf`-typed optional fields) is accepted
as-is via `FunctionDeclaration.parameters_json_schema` - no manual JSON-Schema-to-Gemini-
Schema translation needed.

Live is offered the same curated list text chat is offered, imported from
`mj.agent.llm_tools.LLM_TOOL_NAMES`, and not from the whole registry. That was 51 declarations
against text chat's 21, which put thirty tools on the one channel that has no transcript check
and no argument stripping; the keyword router reaches only 8 of them, so nothing else covered
the gap. Live can only call a function it was given, so the declaration list *is* the gate -
narrowing it is what takes those thirty out of reach. The list is imported rather than repeated
on purpose: two lists are how the two channels drifted apart in the first place, and with the
import a tool added to text chat is offered to voice with no second edit.
"""

from collections.abc import Iterable

from google.genai import types

from mj.agent.llm_tools import LLM_TOOL_NAMES
from mj.tools.registry import ToolRegistry

_NAME_SEP = "__"  # Gemini function names must match [a-zA-Z_][a-zA-Z0-9_]*; "." is not allowed.


def mj_name_to_gemini(mj_name: str) -> str:
    return mj_name.replace(".", _NAME_SEP)


def gemini_name_to_mj(gemini_name: str) -> str:
    return gemini_name.replace(_NAME_SEP, ".")


def build_function_declarations(
    registry: ToolRegistry, names: Iterable[str] = LLM_TOOL_NAMES
) -> list[types.FunctionDeclaration]:
    """Build one Gemini FunctionDeclaration per *offered* tool, in `names` order.

    `names` defaults to the curated list text chat uses, so this is not a place to enumerate
    tools: a name this build has not registered is skipped rather than sent to Live, exactly as
    `build_llm_tool_specs` does for a text turn.
    """
    declarations = []
    for name in names:
        tool = registry.get(name)
        if tool is None:
            continue  # curated but not in this build; the same skip text chat makes
        schema = tool.args_schema.model_json_schema()
        schema.pop("title", None)
        declarations.append(
            types.FunctionDeclaration(
                name=mj_name_to_gemini(tool.name),
                description=tool.description,
                parameters_json_schema=schema,
            )
        )
    return declarations
