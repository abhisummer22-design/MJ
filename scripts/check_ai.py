"""Check the AI providers MJ is set up to use: reachable, answering, and able to call PC tools.

Run from the repo root, on the machine that runs MJ (it reads .env from the working directory, like the engine):

    uv run python scripts/check_ai.py              # every provider that has a key (or the local one)
    uv run python scripts/check_ai.py gemini       # just one: primary, groq or gemini

For each provider it makes the same three kinds of request MJ makes: a plain chat reply, a function-calling
request with the real tool catalogue, and the same again as a stream (which is what chat actually uses).
It never runs a tool, and it never prints an API key - only whether one is set.

If something fails, the line under it says why. That output is safe to paste into a bug report.
"""

from __future__ import annotations

import asyncio
import sys
import time
from typing import Any
from urllib.parse import urlparse

from mj.agent.llm_tools import build_llm_tool_specs
from mj.agent.llm_turn import TOOL_USE_GUIDANCE
from mj.ai import _build_candidate
from mj.ai.base import (
    AIProvider,
    AIRequest,
    ChatMessagePayload,
    TextDelta,
    ToolCallsReady,
)
from mj.ai.prompt import MJ_SYSTEM_PROMPT
from mj.core.config import get_settings
from mj.core.errors import AIException
from mj.tools.registry import get_default_tool_registry

PROVIDERS = ("primary", "groq", "gemini")
TIMEOUT_SECONDS = 60


def _describe(err: BaseException) -> str:
    if isinstance(err, AIException):
        return f"{err.code}: {err.message}"
    return f"{type(err).__name__}: {err}"


def _has_key(settings: Any, name: str) -> bool:
    key = {"primary": settings.AI_API_KEY, "groq": settings.AI_GROQ_API_KEY, "gemini": settings.AI_GEMINI_API_KEY}[name]
    return bool(key and key.strip())


def _model_and_url(settings: Any, name: str) -> tuple[str, str]:
    if name == "primary":
        return settings.AI_MODEL or "", settings.AI_BASE_URL or ""
    if name == "groq":
        return settings.AI_GROQ_MODEL, settings.AI_GROQ_BASE_URL
    return settings.AI_GEMINI_MODEL, settings.AI_GEMINI_BASE_URL


def _request(model: str, user: str, *, tools: list[dict[str, Any]] | None, stream: bool) -> AIRequest:
    system = MJ_SYSTEM_PROMPT + (TOOL_USE_GUIDANCE if tools else "")
    return AIRequest(
        model=model,
        messages=[ChatMessagePayload(role="system", content=system), ChatMessagePayload(role="user", content=user)],
        temperature=0.3,
        max_tokens=512,
        stream=stream,
        tools=tools,
        tool_choice="auto" if tools else None,
    )


async def _timed(label: str, work: Any) -> bool:
    started = time.perf_counter()
    try:
        detail = await asyncio.wait_for(work, timeout=TIMEOUT_SECONDS)
    except Exception as err:  # noqa: BLE001 - the point is to show whatever went wrong
        print(f"    FAIL  {label:<28} {time.perf_counter() - started:5.1f}s  {_describe(err)}")
        return False
    print(f"    ok    {label:<28} {time.perf_counter() - started:5.1f}s  {detail}")
    return True


async def _check_provider(name: str, provider: AIProvider, model: str) -> list[bool]:
    specs = build_llm_tool_specs(get_default_tool_registry())
    results: list[bool] = []

    async def chat() -> str:
        response = await provider.generate(_request(model, "Reply with the single word: pong", tools=None, stream=False))
        return f"reply {response.content.strip()[:40]!r}"

    async def tool_call() -> str:
        response = await provider.generate(_request(model, "volume 30 kar do", tools=specs, stream=False))
        if not response.tool_calls:
            raise RuntimeError(f"no tool call came back (it said {response.content.strip()[:60]!r})")
        call = response.tool_calls[0]
        if call.error:
            raise RuntimeError(f"unreadable arguments for {call.name}: {call.error}")
        return f"{call.name} {call.arguments}"

    async def streamed_tool_call() -> str:
        calls: list[Any] = []
        text = ""
        async for event in provider.stream_events(_request(model, "notepad kholo", tools=specs, stream=True)):
            if isinstance(event, TextDelta):
                text += event.text
            elif isinstance(event, ToolCallsReady):
                calls.extend(event.calls)
        if not calls:
            raise RuntimeError(f"no tool call came back (it said {text.strip()[:60]!r})")
        return f"{calls[0].name} {calls[0].arguments}"

    async def streamed_answer() -> str:
        text = ""
        calls = 0
        async for event in provider.stream_events(_request(model, "hello", tools=specs, stream=True)):
            if isinstance(event, TextDelta):
                text += event.text
            elif isinstance(event, ToolCallsReady):
                calls += len(event.calls)
        if calls:
            raise RuntimeError("it called a tool for a plain greeting")
        return f"reply {text.strip()[:40]!r}"

    results.append(await _timed("plain chat", chat()))
    results.append(await _timed("function call (plain)", tool_call()))
    results.append(await _timed("function call (streamed)", streamed_tool_call()))
    results.append(await _timed("greeting, no tool (streamed)", streamed_answer()))
    return results


async def main(wanted: list[str]) -> int:
    settings = get_settings()
    order = [n.strip().lower() for n in settings.AI_PROVIDER_ORDER.split(",") if n.strip()] or list(PROVIDERS)
    print(f"Provider order in effect: {' -> '.join(order)}")
    print(f"Text-chat tool calling: AGENT_LLM_ROUTING={settings.AGENT_LLM_ROUTING}")
    print()

    problems = 0
    checked = 0
    for name in PROVIDERS:
        if wanted and name not in wanted:
            continue
        model, url = _model_and_url(settings, name)
        host = urlparse(url).netloc or url or "(not set)"
        if name != "primary" and not _has_key(settings, name):
            print(f"[{name}] no API key set - skipped")
            continue
        provider = _build_candidate(name, settings, TIMEOUT_SECONDS)
        if provider is None or not url:
            print(f"[{name}] not configured - skipped")
            continue

        checked += 1
        position = order.index(name) + 1 if name in order else None
        print(
            f"[{name}] model={model or '(default)'} host={host} key={'set' if _has_key(settings, name) else 'none'} "
            f"asked #{position if position else 'never (not in AI_PROVIDER_ORDER)'}"
        )
        print(f"    reasoning_effort sent: {settings.reasoning_effort_for(name) or '(nothing)'}")
        health = await provider.health_check()
        print(f"    endpoint: {health.status} - {health.details or ''}")
        outcomes = await _check_provider(name, provider, model)
        failed = outcomes.count(False)
        problems += failed
        print(f"    => {'ALL GOOD' if not failed else f'{failed} of {len(outcomes)} checks failed'}")
        print()

    if not checked:
        print("Nothing to check: no provider is configured. Set AI_BASE_URL, or add a Gemini/Groq key.")
        return 1
    print("Done." if not problems else f"Done, with {problems} failed check(s) above.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main([arg.lower() for arg in sys.argv[1:]])))
