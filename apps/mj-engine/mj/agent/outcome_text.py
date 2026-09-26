"""How a tool's output is put in front of a model that has to put it into words, written or spoken.

A web search is the case that needs care: its raw output carries timestamps, scores and timings that a model has
no use for and that push the results it can answer from out of a small budget. It is shown as a short list -
what each result is called, what it says, where it came from - and every other tool's output stays compact JSON.
"""

import json
from typing import Any

MAX_SNIPPET_CHARS = 280
"""How much of one result's text is shown; a search snippet is a sentence or two, so this rarely cuts."""


def compact_json(value: Any, limit: int) -> str:
    """`value` as JSON without spaces, cut to `limit` characters."""
    text = json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _result_line(index: int, item: dict[str, Any], include_urls: bool) -> str:
    title = " ".join(str(item.get("title") or "").split())
    snippet = " ".join(str(item.get("snippet") or "").split())
    if len(snippet) > MAX_SNIPPET_CHARS:
        snippet = snippet[: MAX_SNIPPET_CHARS - 1] + "…"
    where = str(item.get("url") or "").strip() if include_urls else str(item.get("source_domain") or "").strip()
    line = f"{index}. " + " - ".join(part for part in (title, snippet) if part)
    return f"{line} ({where})" if where else line


def search_results_text(data: dict[str, Any], limit: int, *, include_urls: bool) -> str:
    """A web search as a list a model can answer from. Web addresses only when the answer is written: nobody wants
    them read out loud, so a spoken answer gets the name of the site instead."""
    query = data.get("query", "")
    results = [item for item in (data.get("results") or []) if isinstance(item, dict)]
    if not results:
        return f"The web search for {query!r} found no results."

    lines = [f"Web search for {query!r}: {len(results)} result(s), best first."]
    used = len(lines[0])
    for index, item in enumerate(results, start=1):
        line = _result_line(index, item, include_urls)
        # Whole results only, but never fewer than one: an answer needs something to stand on.
        if index > 1 and used + 1 + len(line) > limit:
            break
        lines.append(line)
        used += 1 + len(line)
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def outcome_text(tool_name: str, data: Any, limit: int, *, include_urls: bool = True) -> str:
    """What one tool reported, in a form a model can put into words within `limit` characters."""
    if tool_name == "web.search" and isinstance(data, dict) and "results" in data:
        return search_results_text(data, limit, include_urls=include_urls)
    return compact_json(data, limit)
