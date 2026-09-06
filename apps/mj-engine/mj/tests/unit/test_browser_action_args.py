"""Unit tests for BrowserSearchArgs' 'engine' alias and ScrollArgs' 'pixels' alias."""

from mj.tools.web.browser_tool import BrowserSearchArgs, ScrollArgs


def test_search_engine_field_used_directly():
    args = BrowserSearchArgs.model_validate({"query": "cricket score", "engine": "bing"})
    assert args.engine == "bing"


def test_search_engine_alias_maps_to_engine():
    """Verified live: Gemini Live sends 'search_engine' rather than 'engine' for this tool.
    Before this alias existed, 'search_engine' was silently dropped and the search always ran
    on the default engine ('google') regardless of which one was actually requested."""
    args = BrowserSearchArgs.model_validate({"query": "cricket score", "search_engine": "bing"})
    assert args.engine == "bing"


def test_explicit_engine_wins_over_search_engine_alias():
    args = BrowserSearchArgs.model_validate({"query": "x", "engine": "duckduckgo", "search_engine": "bing"})
    assert args.engine == "duckduckgo"


def test_pixels_field_used_directly():
    args = ScrollArgs.model_validate({"pixels": 1200})
    assert args.pixels == 1200


def test_amount_alias_maps_to_pixels():
    """Verified live: Gemini Live sends 'amount' rather than 'pixels' for this tool. Before
    this alias existed, 'amount' was silently dropped and the scroll distance always fell
    back to the 'pixels' field's own default (500) regardless of the distance requested."""
    args = ScrollArgs.model_validate({"amount": 1200})
    assert args.pixels == 1200


def test_no_pixels_or_amount_falls_back_to_default():
    args = ScrollArgs.model_validate({})
    assert args.pixels == 500
