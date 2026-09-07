"""Proactive assistance: surfacing what MJ noticed, only when the user opts in (Phase 6.7)."""

from mj.proactive.models import Suggestion, SuggestionAction, SuggestionKind, SuggestionSeverity
from mj.proactive.service import collect_suggestions

__all__ = [
    "Suggestion",
    "SuggestionAction",
    "SuggestionKind",
    "SuggestionSeverity",
    "collect_suggestions",
]
