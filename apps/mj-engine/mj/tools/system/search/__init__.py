"""Controlled File & Folder Search package."""

from mj.tools.system.search.errors import (
    InvalidSearchQueryError,
    InvalidSearchScopeError,
    SearchError,
    SearchErrorCode,
    SearchLimitInvalidError,
    SearchScopeAccessDeniedError,
    SearchScopeNotFoundError,
    SearchTimeoutError,
    SearchVerificationFailedError,
)
from mj.tools.system.search.models import (
    SearchFilesArgs,
    SearchObjectType,
    SearchObservationSummary,
    SearchResultItem,
    SearchResultPayload,
)
from mj.tools.system.search.provider import (
    FakeFileSearchProvider,
    FileSearchProvider,
    WindowsFileSearchProvider,
)
from mj.tools.system.search.ranking import SearchResultDeduplicator, SearchResultRanker
from mj.tools.system.search.scope_resolver import SearchScopeResolver
from mj.tools.system.search.service import FileSearchService
from mj.tools.system.search.validator import SearchQueryValidator
from mj.tools.system.search.verifier import SearchResultVerifier

__all__ = [
    "FakeFileSearchProvider",
    "FileSearchProvider",
    "FileSearchService",
    "InvalidSearchQueryError",
    "InvalidSearchScopeError",
    "SearchError",
    "SearchErrorCode",
    "SearchFilesArgs",
    "SearchLimitInvalidError",
    "SearchObjectType",
    "SearchObservationSummary",
    "SearchQueryValidator",
    "SearchResultDeduplicator",
    "SearchResultItem",
    "SearchResultPayload",
    "SearchResultRanker",
    "SearchResultVerifier",
    "SearchScopeAccessDeniedError",
    "SearchScopeNotFoundError",
    "SearchScopeResolver",
    "SearchTimeoutError",
    "SearchVerificationFailedError",
    "WindowsFileSearchProvider",
]
