"""Converts MJ's registered tools into Gemini Live function declarations.

Verified live against the real Live API: Pydantic's own `model_json_schema()` output
(including `$defs`/`$ref` for nested enums, and `anyOf`-typed optional fields) is accepted
as-is via `FunctionDeclaration.parameters_json_schema` - no manual JSON-Schema-to-Gemini-
Schema translation needed. All 47 currently registered tools were accepted together in one
Live session and correctly triggered from natural language.
"""

from google.genai import types

from mj.tools.registry import ToolRegistry

_NAME_SEP = "__"  # Gemini function names must match [a-zA-Z_][a-zA-Z0-9_]*; "." is not allowed.


def mj_name_to_gemini(mj_name: str) -> str:
    return mj_name.replace(".", _NAME_SEP)


def gemini_name_to_mj(gemini_name: str) -> str:
    return gemini_name.replace(_NAME_SEP, ".")


def build_function_declarations(registry: ToolRegistry) -> list[types.FunctionDeclaration]:
    """Build one Gemini FunctionDeclaration per registered tool."""
    declarations = []
    for tool in registry.list_tools():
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
