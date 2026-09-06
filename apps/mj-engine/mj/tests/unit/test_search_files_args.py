"""Unit tests for SearchFilesArgs' 'path' alias for 'scope'."""

from mj.tools.system.search.models import SearchFilesArgs


def test_scope_field_used_directly():
    args = SearchFilesArgs.model_validate({"query": "report.pdf", "scope": "Documents"})
    assert args.scope == "Documents"


def test_path_alias_maps_to_scope():
    """Verified live: Gemini Live sends 'path' rather than 'scope' for this tool. Before this
    alias existed, 'path' was silently dropped and the search ran against the 'scope'
    field's own default ('Downloads') instead of the folder the user actually named."""
    args = SearchFilesArgs.model_validate({"query": "report.pdf", "path": "Documents"})
    assert args.scope == "Documents"


def test_explicit_scope_wins_over_path_alias():
    args = SearchFilesArgs.model_validate({"query": "report.pdf", "scope": "Desktop", "path": "Documents"})
    assert args.scope == "Desktop"


def test_no_scope_or_path_falls_back_to_default():
    args = SearchFilesArgs.model_validate({"query": "report.pdf"})
    assert args.scope == "Downloads"


def test_location_alias_maps_to_scope():
    """Verified live: on a later run Gemini Live sent 'location' instead of 'path' for the
    same request, showing the model's guessed key name is not even consistent run to run."""
    args = SearchFilesArgs.model_validate({"query": "report.pdf", "location": "Documents"})
    assert args.scope == "Documents"
