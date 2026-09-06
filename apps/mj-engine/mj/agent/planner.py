"""Task planner decomposing one user request into an ordered list of tool steps.

Before this, the controller built exactly one step per request, so a request naming
two actions ("Chrome kholo aur Downloads kholo") could only ever perform the first
one. The AgentLoop already executes N steps - only the decomposition was missing.

Two layers, cheapest first:

1. Rules split the request on conjunctions and keep the split only when every part
   independently resolves to a registered tool. A split that produces a part nobody
   can execute is not a plan, it is a mangled sentence, so it is discarded whole.
2. The LLM is asked for a plan only when the rules found a single step but the text
   still reads as multi-intent. It costs a round trip, so it is not on the path of
   the ordinary one-action command.

Every planned step is validated against the tool registry before it is returned.
Planning decides only *what* to attempt; the PermissionEngine in AgentLoop still
decides whether each step is allowed to run, exactly as it does for a single step.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from mj.core.logging import get_logger
from mj.tools.registry import ToolRegistry

logger = get_logger("mj.agent.planner")

MAX_PLAN_STEPS = 6
"""Upper bound on steps in one plan. A personal-assistant request that genuinely
needs more than this is better refused than half-performed."""

PLANNING_TIMEOUT_SECONDS = 8
"""Hard cap on the planning round trip. Planning happens before the user sees
anything happen at all, so an unreachable provider must fail fast to the rule-based
plan rather than making the whole request look hung."""

# Sequencers a request uses to chain actions. Ordered longest-first so that
# "uske baad" is not consumed by a bare "baad".
_SPLIT_PATTERN = re.compile(
    r"\s+(?:uske\s+baad|iske\s+baad|aur\s+phir|and\s+then|phir\s+se|phir|then|aur|and)\s+",
    re.IGNORECASE,
)

# Words that make a request read as more than one action even when the split rules
# cannot cut it cleanly - the signal to spend an LLM round trip.
_MULTI_INTENT_MARKERS = (
    " aur ",
    " and ",
    " phir ",
    " then ",
    " uske baad ",
    " iske baad ",
    " ke baad ",
)


class PlannedStep(BaseModel):
    """One validated, executable step of a plan."""

    description: str = Field(..., min_length=1, description="What this step does, in one line")
    tool_name: str = Field(..., min_length=1, description="Registered tool to invoke")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Arguments for the tool call")


ResolveFn = Callable[[Any, Any, str], tuple[str | None, dict[str, Any]]]
"""Signature of the controller's single-request tool resolver: (route, resolved_request, text)."""

SubResolverFn = Callable[[str], Any]
"""Re-extracts entities for one part of a split request, returning a resolved request."""


def split_into_subrequests(text: str) -> list[str]:
    """Split a request on action sequencers, returning one entry when it does not chain.

    Pure and side-effect free so the splitting rules can be tested without a registry,
    a router, or an AI provider.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return []

    parts = [part.strip(" ,.;") for part in _SPLIT_PATTERN.split(cleaned)]
    parts = [part for part in parts if part]
    return parts if len(parts) > 1 else [cleaned]


def looks_multi_intent(text: str) -> bool:
    """Whether the request reads as chaining more than one action."""
    padded = f" {(text or '').lower()} "
    return any(marker in padded for marker in _MULTI_INTENT_MARKERS)


class TaskPlanner:
    """Builds an ordered, registry-validated list of steps for one user request."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        resolve_fn: ResolveFn,
        ai_provider_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.tool_registry = tool_registry
        self.resolve_fn = resolve_fn
        self._ai_provider_factory = ai_provider_factory

    def plan_by_rules(
        self,
        text: str,
        route: Any,
        resolved_req: Any,
        sub_resolver: SubResolverFn | None = None,
    ) -> list[PlannedStep]:
        """Resolve each conjunction-separated part to a tool, or return a single step.

        The multi-step result is kept only if every part resolved: a plan where one
        part silently resolved to nothing would drop an action the user asked for
        while reporting the rest as done.
        """
        parts = split_into_subrequests(text)
        steps: list[PlannedStep] = []

        for part in parts:
            # Entities extracted from the whole sentence belong to whichever action
            # mentioned them. Reusing them for every part makes "notepad kholo aur
            # volume 30 kar do" try to open an application called "30", so each part
            # is re-resolved against its own text when a resolver is available.
            part_entities = resolved_req
            if sub_resolver is not None and len(parts) > 1:
                part_entities = sub_resolver(part)

            tool_name, arguments = self.resolve_fn(route, part_entities, part)
            if not tool_name:
                if len(parts) > 1:
                    return []
                continue
            steps.append(PlannedStep(description=f"Execute {tool_name}", tool_name=tool_name, arguments=arguments))

        return steps

    async def plan_with_llm(self, text: str) -> list[PlannedStep]:
        """Ask the model for a step list, constrained to registered tools."""
        provider = self._get_provider()
        if provider is None:
            return []

        from mj.ai.base import AIRequest, ChatMessagePayload

        try:
            response = await provider.generate(
                AIRequest(
                    model="",
                    messages=[
                        ChatMessagePayload(role="system", content=self._build_planner_prompt()),
                        ChatMessagePayload(role="user", content=text),
                    ],
                    temperature=0.0,
                    max_tokens=700,
                    stream=False,
                )
            )
        except Exception:
            logger.warning("LLM planning call failed; falling back to rule-based plan", exc_info=True)
            return []

        return self._parse_llm_plan(response.content or "")

    async def create_plan(
        self,
        text: str,
        route: Any,
        resolved_req: Any,
        sub_resolver: SubResolverFn | None = None,
    ) -> list[PlannedStep]:
        """Return the ordered steps for this request, rules first and LLM only if needed."""
        steps = self.plan_by_rules(text, route, resolved_req, sub_resolver=sub_resolver)
        if len(steps) > 1:
            return steps[:MAX_PLAN_STEPS]

        if looks_multi_intent(text):
            llm_steps = await self.plan_with_llm(text)
            if len(llm_steps) > 1:
                return llm_steps[:MAX_PLAN_STEPS]

        if steps:
            return steps[:MAX_PLAN_STEPS]

        # A rejected split and no usable model plan must not leave the request worse
        # off than before planning existed: resolve the whole sentence as one action,
        # which is exactly what the controller used to do.
        tool_name, arguments = self.resolve_fn(route, resolved_req, text)
        if tool_name:
            return [PlannedStep(description=f"Execute {tool_name}", tool_name=tool_name, arguments=arguments)]
        return []

    def _get_provider(self) -> Any | None:
        if self._ai_provider_factory is not None:
            return self._ai_provider_factory()
        try:
            from mj.ai import get_ai_provider
            from mj.core.config import get_settings

            settings = get_settings()
            # Tests must not reach the network: without this the provider chain tries
            # every configured fallback against an unreachable gateway, turning a
            # 4-second test file into a multi-minute hang.
            if settings.APP_ENV == "test" or not settings.is_ai_configured:
                return None
            return get_ai_provider(settings, timeout_override=PLANNING_TIMEOUT_SECONDS)
        except Exception:
            logger.warning("No AI provider available for planning", exc_info=True)
            return None

    def _build_planner_prompt(self) -> str:
        catalog = "\n".join(f"- {tool.name}: {tool.description}" for tool in self.tool_registry.list_tools())
        return (
            "You break a user's request into the ordered tool calls needed to perform it "
            "on their Windows PC.\n\n"
            "Available tools:\n"
            f"{catalog}\n\n"
            "Reply with ONLY a JSON array, no prose and no code fences. Each element is "
            '{"tool": "<exact tool name from the list>", "arguments": {...}, '
            '"description": "<short line>"}.\n'
            f"Use at most {MAX_PLAN_STEPS} steps, in the order they must run. Use only tool "
            "names from the list above. If the request needs just one tool, return a "
            "single-element array. If no listed tool can do it, return []."
        )

    def _parse_llm_plan(self, content: str) -> list[PlannedStep]:
        """Parse and validate a model-produced plan, dropping anything unexecutable."""
        payload = content.strip()
        # Models wrap JSON in fences even when told not to; take the outermost array.
        match = re.search(r"\[.*\]", payload, re.DOTALL)
        if not match:
            return []

        try:
            raw_steps = json.loads(match.group(0))
        except json.JSONDecodeError:
            logger.warning("LLM plan was not valid JSON; ignoring it")
            return []

        if not isinstance(raw_steps, list):
            return []

        steps: list[PlannedStep] = []
        for raw in raw_steps:
            if not isinstance(raw, dict):
                continue
            tool_name = str(raw.get("tool") or raw.get("tool_name") or "").strip()
            # A hallucinated tool name would fail deep in execution with a confusing
            # error; rejecting it here keeps the plan honest about what it can do.
            if not tool_name or not self.tool_registry.has(tool_name):
                logger.warning("Dropping planned step for unregistered tool %r", tool_name)
                continue
            arguments = raw.get("arguments") or raw.get("args") or {}
            if not isinstance(arguments, dict):
                arguments = {}
            steps.append(
                PlannedStep(
                    description=str(raw.get("description") or f"Execute {tool_name}"),
                    tool_name=tool_name,
                    arguments=arguments,
                )
            )

        return steps
