"""Unit tests for how a tool's output is shown to a model that has to put it into words."""

import json

from mj.agent.outcome_text import MAX_SNIPPET_CHARS, outcome_text, search_results_text

SEARCH = {
    "query": "latest gemini model",
    "results": [
        {
            "title": "Gemini models",
            "url": "https://ai.google.dev/gemini-api/docs/models",
            "snippet": "The newest Gemini models are Gemini 3.8 Flash and Gemini 3.8 Live.",
            "source_domain": "ai.google.dev",
            "rank": 1,
            "score": 1.3,
            "retrieved_at": "2026-09-26T10:00:00Z",
        },
        {
            "title": "Gemini - Google DeepMind",
            "url": "https://deepmind.google/models/gemini/",
            "snippet": "Gemini 3.8 is Google's most capable model family so far.",
            "source_domain": "deepmind.google",
            "rank": 2,
            "score": 0.9,
            "retrieved_at": "2026-09-26T10:00:00Z",
        },
    ],
    "total_found": 2,
    "provider": "duckduckgo",
    "execution_time_ms": 812.5,
    "status": "COMPLETED",
}


def _many_results(count: int) -> dict:
    results = [{"title": f"Result {n}", "snippet": "x" * 200, "source_domain": "a.com"} for n in range(1, count + 1)]
    return {"query": "q", "results": results}


def test_a_written_answer_gets_the_results_with_their_addresses():
    text = outcome_text("web.search", SEARCH, 1500)

    assert "Gemini 3.8 Flash" in text
    assert "https://ai.google.dev/gemini-api/docs/models" in text
    assert "retrieved_at" not in text and "execution_time_ms" not in text  # nothing a model can answer from


def test_a_spoken_answer_gets_the_site_names_instead_of_addresses():
    text = outcome_text("web.search", SEARCH, 1500, include_urls=False)

    assert "ai.google.dev" in text and "deepmind.google" in text
    assert "http" not in text


def test_only_whole_results_are_kept_within_the_limit_and_never_fewer_than_one():
    fits_two = search_results_text(_many_results(8), 500, include_urls=False)
    assert len(fits_two) <= 500
    assert "Result 1" in fits_two and "Result 2" in fits_two and "Result 3" not in fits_two

    cut = search_results_text(_many_results(8), 100, include_urls=False)
    assert len(cut) <= 100 and "Result 1" in cut  # one result is always kept, cut if it has to be


def test_a_long_snippet_is_cut():
    data = {"query": "q", "results": [{"title": "T", "snippet": "word " * 200, "source_domain": "a.com"}]}

    text = search_results_text(data, 5000, include_urls=False)

    assert len(text.splitlines()[1]) < MAX_SNIPPET_CHARS + 40
    assert "…" in text


def test_a_search_with_no_results_says_so_rather_than_saying_nothing():
    text = outcome_text("web.search", {"query": "zzzz", "results": [], "status": "EMPTY"}, 1500)

    assert "found no results" in text and "zzzz" in text


def test_every_other_tool_stays_compact_json_as_before():
    data = {"volume_percent": 42, "muted": False}

    assert outcome_text("system.volume_control", data, 1500) == json.dumps(data, separators=(",", ":"))

    long_output = outcome_text("system.process_monitor", {"processes": ["x" * 50] * 100}, 200)
    assert len(long_output) == 200 and long_output.endswith("…")
