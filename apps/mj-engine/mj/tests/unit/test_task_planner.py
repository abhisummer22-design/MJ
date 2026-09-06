"""Unit tests for the multi-step TaskPlanner (Phase 6.3)."""

from typing import Any

import pytest

from mj.agent.planner import (
    MAX_PLAN_STEPS,
    PlannedStep,
    TaskPlanner,
    looks_multi_intent,
    split_into_subrequests,
)
from mj.tools.registry import get_default_tool_registry


class _FakeAIResponse:
    def __init__(self, content: str) -> None:
        self.content = content


class _FakeProvider:
    """Stands in for the AI provider, recording what the planner asked it."""

    def __init__(self, content: str) -> None:
        self.content = content
        self.requests: list[Any] = []

    async def generate(self, request: Any) -> _FakeAIResponse:
        self.requests.append(request)
        return _FakeAIResponse(self.content)


def _resolver_for(mapping: dict[str, tuple[str | None, dict[str, Any]]]):
    """Build a resolve_fn that maps request text to a (tool, args) pair."""

    def resolve(_route: Any, _resolved: Any, text: str) -> tuple[str | None, dict[str, Any]]:
        for key, value in mapping.items():
            if key.lower() in text.lower():
                return value
        return None, {}

    return resolve


def _planner(mapping: dict[str, tuple[str | None, dict[str, Any]]], llm_content: str | None = None) -> TaskPlanner:
    provider = _FakeProvider(llm_content) if llm_content is not None else None
    return TaskPlanner(
        tool_registry=get_default_tool_registry(),
        resolve_fn=_resolver_for(mapping),
        ai_provider_factory=(lambda: provider) if provider else (lambda: None),
    )


# ==========================================
# Splitting rules
# ==========================================


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Chrome kholo aur Downloads kholo", ["Chrome kholo", "Downloads kholo"]),
        ("Chrome kholo phir volume 30 kar do", ["Chrome kholo", "volume 30 kar do"]),
        ("open notepad and then close it", ["open notepad", "close it"]),
        ("notepad kholo uske baad brightness badhao", ["notepad kholo", "brightness badhao"]),
    ],
)
def test_split_separates_chained_requests(text: str, expected: list[str]):
    assert split_into_subrequests(text) == expected


@pytest.mark.parametrize(
    "text",
    ["notepad kholo", "test.txt ko final.txt rename karo", "volume 30 percent kar do"],
)
def test_split_leaves_single_action_intact(text: str):
    assert split_into_subrequests(text) == [text]


def test_split_of_empty_text_is_empty():
    assert split_into_subrequests("   ") == []


def test_looks_multi_intent_detection():
    assert looks_multi_intent("chrome kholo aur notepad kholo") is True
    assert looks_multi_intent("notepad kholo") is False


# ==========================================
# Rule-based planning
# ==========================================


@pytest.mark.asyncio
async def test_chained_request_becomes_multiple_steps():
    planner = _planner(
        {
            "chrome": ("system.open_application", {"application": "Chrome"}),
            "volume": ("system.set_volume", {"value": 30}),
        }
    )

    steps = await planner.create_plan("Chrome kholo aur volume 30 kar do", route=None, resolved_req=None)

    assert [s.tool_name for s in steps] == ["system.open_application", "system.set_volume"]
    assert steps[1].arguments == {"value": 30}


@pytest.mark.asyncio
async def test_single_action_stays_one_step():
    planner = _planner({"notepad": ("system.open_application", {"application": "Notepad"})})

    steps = await planner.create_plan("notepad kholo", route=None, resolved_req=None)

    assert len(steps) == 1
    assert steps[0].tool_name == "system.open_application"


@pytest.mark.asyncio
async def test_unresolvable_request_plans_nothing():
    planner = _planner({})

    assert await planner.create_plan("blah blah", route=None, resolved_req=None) == []


@pytest.mark.asyncio
async def test_each_step_resolves_entities_from_its_own_text():
    """Caught live: entities extracted from the whole sentence belong to whichever
    action mentioned them. Reusing them for every part made "notepad kholo aur volume
    30 kar do" plan an application launch for an app named "30"."""

    def resolve(_route: Any, resolved: Any, text: str) -> tuple[str | None, dict[str, Any]]:
        entity = getattr(resolved, "entity", None)
        if "kholo" in text:
            return "system.open_application", {"application": entity}
        return "system.set_volume", {"value": entity}

    # Stands in for entity extraction: whole-sentence extraction finds "30" first.
    def sub_resolver(part: str) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(entity="Notepad" if "notepad" in part else "30")

    planner = TaskPlanner(
        tool_registry=get_default_tool_registry(),
        resolve_fn=resolve,
        ai_provider_factory=lambda: None,
    )

    from types import SimpleNamespace

    whole_sentence_entities = SimpleNamespace(entity="30")
    steps = await planner.create_plan(
        "notepad kholo aur volume 30 kar do",
        route=None,
        resolved_req=whole_sentence_entities,
        sub_resolver=sub_resolver,
    )

    assert steps[0].arguments == {"application": "Notepad"}
    assert steps[1].arguments == {"value": "30"}


def test_partial_split_is_discarded_rather_than_dropping_an_action():
    """If one half of a chained request resolves to nothing, the whole split is
    rejected - performing half of what was asked while reporting success is worse
    than not splitting at all."""
    planner = _planner({"chrome": ("system.open_application", {"application": "Chrome"})})

    assert planner.plan_by_rules("Chrome kholo aur kuch ajeeb karo", route=None, resolved_req=None) == []


# ==========================================
# LLM fallback
# ==========================================


@pytest.mark.asyncio
async def test_llm_plan_used_when_rules_cannot_split():
    """Rules resolve the sentence as one step, but it reads as two actions - the
    model's plan is used instead."""
    llm_plan = """[
      {"tool": "system.open_application", "arguments": {"application": "Notepad"}, "description": "Open Notepad"},
      {"tool": "system.set_volume", "arguments": {"value": 20}, "description": "Set volume"}
    ]"""
    planner = _planner({"notepad": ("system.open_application", {"application": "Notepad"})}, llm_content=llm_plan)

    steps = await planner.create_plan("notepad kholo aur awaaz dheemi kar do", route=None, resolved_req=None)

    assert [s.tool_name for s in steps] == ["system.open_application", "system.set_volume"]


@pytest.mark.asyncio
async def test_llm_not_called_for_single_intent_request():
    provider = _FakeProvider("[]")
    planner = TaskPlanner(
        tool_registry=get_default_tool_registry(),
        resolve_fn=_resolver_for({"notepad": ("system.open_application", {"application": "Notepad"})}),
        ai_provider_factory=lambda: provider,
    )

    await planner.create_plan("notepad kholo", route=None, resolved_req=None)

    assert provider.requests == []


def test_llm_steps_for_unregistered_tools_are_dropped():
    planner = _planner({})
    parsed = planner._parse_llm_plan(
        '[{"tool": "system.open_application", "arguments": {}},'
        ' {"tool": "system.definitely_not_a_tool", "arguments": {}}]'
    )

    assert [s.tool_name for s in parsed] == ["system.open_application"]


def test_llm_plan_wrapped_in_code_fence_is_still_parsed():
    planner = _planner({})
    parsed = planner._parse_llm_plan('Sure!\n```json\n[{"tool": "system.get_volume", "arguments": {}}]\n```')

    assert [s.tool_name for s in parsed] == ["system.get_volume"]


def test_malformed_llm_plan_yields_no_steps():
    planner = _planner({})

    assert planner._parse_llm_plan("not json at all") == []
    assert planner._parse_llm_plan('[{"tool": ') == []


@pytest.mark.asyncio
async def test_plan_is_capped_at_max_steps():
    long_plan = ",".join(['{"tool": "system.get_volume", "arguments": {}}'] * (MAX_PLAN_STEPS + 4))
    planner = _planner({}, llm_content=f"[{long_plan}]")

    steps = await planner.create_plan("ye karo aur wo karo", route=None, resolved_req=None)

    assert len(steps) == MAX_PLAN_STEPS


@pytest.mark.asyncio
async def test_llm_failure_still_performs_the_single_resolvable_action():
    """Split rejected and the model unavailable: the request must still do what the
    old single-step controller would have done, not silently become a no-op."""

    class _BrokenProvider:
        async def generate(self, request: Any) -> Any:
            raise RuntimeError("provider down")

    planner = TaskPlanner(
        tool_registry=get_default_tool_registry(),
        resolve_fn=_resolver_for({"notepad": ("system.open_application", {"application": "Notepad"})}),
        ai_provider_factory=lambda: _BrokenProvider(),
    )

    steps = await planner.create_plan("notepad kholo aur kuch aur karo", route=None, resolved_req=None)

    assert [s.tool_name for s in steps] == ["system.open_application"]


@pytest.mark.asyncio
async def test_no_regression_when_whole_text_resolves_but_split_does_not():
    """ "notepad aur calculator kholo" splits into a part that alone resolves to
    nothing; with no model available it must still fall back to the whole-sentence
    resolution rather than refusing the request."""
    planner = _planner({"kholo": ("system.open_application", {"application": "Notepad"})})

    steps = await planner.create_plan("notepad aur calculator kholo", route=None, resolved_req=None)

    assert [s.tool_name for s in steps] == ["system.open_application"]


def test_planned_step_requires_a_tool_name():
    with pytest.raises(ValueError):
        PlannedStep(description="x", tool_name="", arguments={})
