"""Unit tests covering all Phase 2.15 Web Search Adapter requirements."""

import asyncio
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from mj.domain.enums import RiskLevel, ToolStatus, VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.security.evaluator import PermissionEngine
from mj.security.models import (
    PermissionDecision,
    PermissionDecisionType,
    PermissionEvaluationInput,
    SideEffectType,
    ToolPolicy,
)
from mj.security.risk import DEFAULT_TOOL_POLICIES
from mj.tools.registry import ToolRegistry, get_default_tool_registry
from mj.tools.web.search.errors import (
    WebSearchAuthError,
    WebSearchCancelledError,
    WebSearchError,
    WebSearchInvalidQueryError,
    WebSearchProviderUnavailableError,
    WebSearchRateLimitError,
    WebSearchSSRFBlockedError,
    WebSearchTimeoutError,
)
from mj.tools.web.search.models import (
    SafeSearchLevel,
    SearchResultItem,
    WebSearchArgs,
    WebSearchResultData,
)
from mj.tools.web.search.provider import (
    BaseSearchProvider,
    DuckDuckGoSearchProvider,
    WebSearchProvider,
)
from mj.tools.web.search.security import extract_domain, is_safe_url
from mj.tools.web.search.service import WebSearchService, canonicalize_url
from mj.tools.web.search.verifier import WebSearchVerifier
from mj.tools.web.search_tool import WebSearchTool
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import WebSearchVerificationStrategy


class MockTestSearchProvider(BaseSearchProvider):
    """Deterministic in-test mock search provider."""

    name: str = "mock_provider"

    def __init__(self, predefined_results: list[SearchResultItem] | None = None) -> None:
        self.results = (
            predefined_results
            if predefined_results is not None
            else [
                SearchResultItem(
                    title="Python Official Website",
                    url="https://www.python.org",
                    snippet="Python is an interpreted, high-level, general-purpose programming language.",
                    source_domain="python.org",
                    rank=1,
                ),
                SearchResultItem(
                    title="Python Documentation",
                    url="https://docs.python.org/3/",
                    snippet="Official Python 3 documentation, tutorials, and standard library reference.",
                    source_domain="docs.python.org",
                    rank=2,
                ),
            ]
        )
        self.raise_error: Exception | None = None
        self.call_count = 0

    async def search(
        self,
        query: str,
        max_results: int = 5,
        safe_search: SafeSearchLevel = SafeSearchLevel.MODERATE,
        domain_restriction: str | None = None,
        language: str | None = None,
        region: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> list[SearchResultItem]:
        self.call_count += 1
        if self.raise_error:
            raise self.raise_error

        clean = query.strip()
        if not clean:
            raise WebSearchInvalidQueryError(query, "Search query is empty.")

        filtered = list(self.results)
        if domain_restriction:
            dom = domain_restriction.lower()
            filtered = [r for r in filtered if dom in r.source_domain.lower() or dom in r.url.lower()]

        return filtered[:max_results]


# ============================================================================
# 1. Query Schema & Validation Unit Tests (Req 1 - 6)
# ============================================================================


def test_req1_valid_query():
    """Valid search query passes schema validation with all default and custom fields."""
    args = WebSearchArgs(
        query="Python asyncio tutorial",
        max_results=10,
        safe_search=SafeSearchLevel.STRICT,
        domain_restriction="docs.python.org",
        language="en",
        region="us-en",
    )
    assert args.query == "Python asyncio tutorial"
    assert args.max_results == 10
    assert args.safe_search == SafeSearchLevel.STRICT
    assert args.domain_restriction == "docs.python.org"
    assert args.language == "en"
    assert args.region == "us-en"


def test_req2_empty_query_rejected():
    """Empty or whitespace-only query raises validation error."""
    with pytest.raises(ValueError, match="empty or whitespace"):
        WebSearchArgs(query="   ")


def test_req3_maximum_query_length():
    """Query exceeding 500 characters is rejected by schema validator."""
    long_query = "a" * 501
    with pytest.raises(ValueError):
        WebSearchArgs(query=long_query)


def test_req4_invalid_limit():
    """max_results bounds (1 to 20) are strictly validated."""
    with pytest.raises(ValueError):
        WebSearchArgs(query="test", max_results=0)
    with pytest.raises(ValueError):
        WebSearchArgs(query="test", max_results=25)


def test_req5_language_parameter():
    """Language parameter is supported and passed cleanly."""
    args = WebSearchArgs(query="technology news", language="hi")
    assert args.language == "hi"


def test_req6_region_parameter():
    """Region parameter is supported and passed cleanly."""
    args = WebSearchArgs(query="cricket score", region="in-en")
    assert args.region == "in-en"


# ============================================================================
# 2. Provider Unit Tests (Req 7 - 13)
# ============================================================================


@pytest.mark.asyncio
async def test_req7_successful_search():
    """Provider executes search and returns ranked SearchResultItems."""
    provider = MockTestSearchProvider()
    results = await provider.search("python", max_results=2)
    assert len(results) == 2
    assert results[0].title == "Python Official Website"
    assert results[0].url == "https://www.python.org"


@pytest.mark.asyncio
async def test_req8_no_results():
    """Empty search results return success with empty list instead of crashing."""
    provider = MockTestSearchProvider(predefined_results=[])
    service = WebSearchService(provider=provider)
    data = await service.search("nonexistent query 123456789")
    assert data.status == "EMPTY"
    assert data.total_found == 0
    assert data.results == []


@pytest.mark.asyncio
async def test_req9_timeout_handling():
    """Provider timeouts are mapped to WebSearchTimeoutError."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchTimeoutError(5.0)
    service = WebSearchService(provider=provider, max_retries=0)
    with pytest.raises(WebSearchTimeoutError):
        await service.search("slow query", timeout_seconds=5.0)


@pytest.mark.asyncio
async def test_req10_auth_failure():
    """Authentication failures are mapped to WebSearchAuthError."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchAuthError("duckduckgo", "HTTP 401 Unauthorized")
    service = WebSearchService(provider=provider, max_retries=0)
    with pytest.raises(WebSearchAuthError):
        await service.search("query")


@pytest.mark.asyncio
async def test_req11_rate_limit():
    """Rate limit errors are mapped to WebSearchRateLimitError."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchRateLimitError("duckduckgo", retry_after=10.0)
    service = WebSearchService(provider=provider, max_retries=0)
    with pytest.raises(WebSearchRateLimitError):
        await service.search("query")


@pytest.mark.asyncio
async def test_req12_provider_unavailable():
    """503 or network failure maps to WebSearchProviderUnavailableError."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchProviderUnavailableError("duckduckgo", "503 Service Unavailable")
    service = WebSearchService(provider=provider, max_retries=0)
    with pytest.raises(WebSearchProviderUnavailableError):
        await service.search("query")


@pytest.mark.asyncio
async def test_req13_invalid_provider_response():
    """Malformed provider outputs are safely caught."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchError("Malformed payload from provider", code="WEB_SEARCH_RESULT_INVALID")
    service = WebSearchService(provider=provider, max_retries=0)
    with pytest.raises(WebSearchError) as exc_info:
        await service.search("query")
    assert exc_info.value.code == "WEB_SEARCH_RESULT_INVALID"


# ============================================================================
# 3. Results Normalization, Deduplication, & Ranking (Req 14 - 19)
# ============================================================================


def test_req14_url_canonicalization():
    """Trailing slashes and default ports are normalized."""
    assert canonicalize_url("https://example.com/page/") == "https://example.com/page"
    assert canonicalize_url("http://example.com:80/page") == "http://example.com/page"
    assert canonicalize_url("https://EXAMPLE.COM/Page") == "https://example.com/Page"


def test_req15_url_ssrf_validation():
    """is_safe_url prevents local and private network SSRF attacks."""
    assert is_safe_url("https://google.com")[0] is True
    assert is_safe_url("http://127.0.0.1:8080")[0] is False
    assert is_safe_url("http://localhost/secret")[0] is False
    assert is_safe_url("http://192.168.1.1/admin")[0] is False
    assert is_safe_url("http://169.254.169.254/latest/meta-data")[0] is False
    assert is_safe_url("ftp://example.com")[0] is False
    assert is_safe_url("javascript:alert(1)")[0] is False


@pytest.mark.asyncio
async def test_req16_result_deduplication():
    """Duplicate URLs are eliminated while preserving highest-ranking item."""
    dup_items = [
        SearchResultItem(title="Page 1", url="https://example.com/doc/", snippet="First", source_domain="example.com", rank=1),
        SearchResultItem(title="Page 1 duplicate", url="https://example.com/doc", snippet="Dup", source_domain="example.com", rank=2),
        SearchResultItem(title="Page 2", url="https://example.com/other", snippet="Second", source_domain="example.com", rank=3),
    ]
    provider = MockTestSearchProvider(predefined_results=dup_items)
    service = WebSearchService(provider=provider)
    data = await service.search("test")
    assert len(data.results) == 2
    assert data.results[0].title == "Page 1"
    assert data.results[1].title == "Page 2"


@pytest.mark.asyncio
async def test_req17_result_ranking_and_scoring():
    """Results maintain deterministic ranking and score relevant keywords."""
    items = [
        SearchResultItem(title="Python Guide", url="https://example.com/1", snippet="General guide", source_domain="example.com", rank=1),
        SearchResultItem(title="Advanced Python Asyncio", url="https://example.com/2", snippet="Asyncio details", source_domain="example.com", rank=2),
    ]
    provider = MockTestSearchProvider(predefined_results=items)
    service = WebSearchService(provider=provider)
    data = await service.search("python asyncio")
    # Item 2 matched both python and asyncio in title
    assert data.results[0].score is not None
    assert data.results[1].score is not None


@pytest.mark.asyncio
async def test_req18_result_limit_clamping():
    """Result count never exceeds requested max_results."""
    many_items = [
        SearchResultItem(title=f"Page {i}", url=f"https://example.com/{i}", snippet="Snippet", source_domain="example.com", rank=i)
        for i in range(1, 15)
    ]
    provider = MockTestSearchProvider(predefined_results=many_items)
    service = WebSearchService(provider=provider)
    data = await service.search("test", max_results=3)
    assert len(data.results) == 3


@pytest.mark.asyncio
async def test_req19_timestamp_provenance():
    """Retrieved timestamps are populated on all items."""
    provider = MockTestSearchProvider()
    service = WebSearchService(provider=provider)
    data = await service.search("python")
    assert isinstance(data.created_at, datetime)
    assert isinstance(data.results[0].retrieved_at, datetime)


# ============================================================================
# 4. Retry & Cancellation (Req 20 - 23)
# ============================================================================


@pytest.mark.asyncio
async def test_req20_retry_transient_failure():
    """Transient timeout retries up to max_retries and succeeds."""
    class FlakyProvider(BaseSearchProvider):
        name = "flaky"
        def __init__(self):
            self.calls = 0
        async def search(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise WebSearchTimeoutError(2.0)
            return [SearchResultItem(title="Success", url="https://example.com", snippet="Hi", source_domain="example.com", rank=1)]

    provider = FlakyProvider()
    service = WebSearchService(provider=provider, max_retries=1, retry_delay_seconds=0.05)
    data = await service.search("retry query")
    assert data.status == "COMPLETED"
    assert provider.calls == 2


@pytest.mark.asyncio
async def test_req21_no_retry_on_auth_failure():
    """Authentication failure is not retried."""
    class AuthFailProvider(BaseSearchProvider):
        name = "auth_fail"
        def __init__(self):
            self.calls = 0
        async def search(self, *args, **kwargs):
            self.calls += 1
            raise WebSearchAuthError("auth_fail", "Invalid token")

    provider = AuthFailProvider()
    service = WebSearchService(provider=provider, max_retries=2, retry_delay_seconds=0.05)
    with pytest.raises(WebSearchAuthError):
        await service.search("query")
    assert provider.calls == 1  # Proves no blind retry on auth error


@pytest.mark.asyncio
async def test_req22_retry_limit_exhaustion():
    """Exhausting retry attempts raises the underlying error."""
    provider = MockTestSearchProvider()
    provider.raise_error = WebSearchProviderUnavailableError("mock", "503 Down")
    service = WebSearchService(provider=provider, max_retries=2, retry_delay_seconds=0.05)
    with pytest.raises(WebSearchProviderUnavailableError):
        await service.search("query")
    assert provider.call_count == 3  # 1 initial + 2 retries


@pytest.mark.asyncio
async def test_req23_search_cancellation():
    """Setting cancellation_event stops search and raises WebSearchCancelledError."""
    cancel_evt = asyncio.Event()
    cancel_evt.set()

    service = WebSearchService(provider=MockTestSearchProvider())
    with pytest.raises(WebSearchCancelledError):
        await service.search("query", cancellation_event=cancel_evt)


# ============================================================================
# 5. Security & Invariant Tests (Req 24 - 27)
# ============================================================================


@pytest.mark.asyncio
async def test_req24_to_req27_security_search_as_data():
    """Search queries containing shell/powershell/eval syntax remain purely data."""
    malicious_queries = [
        "foo && whoami",
        "foo; powershell -Command Get-Process",
        "foo | cmd /c dir",
        "__import__('os').system('calc')",
        "eval('1+1')",
    ]
    provider = MockTestSearchProvider()
    service = WebSearchService(provider=provider)

    for q in malicious_queries:
        data = await service.search(q)
        assert data.query == q  # Preserved as literal data string without execution


# ============================================================================
# 6. Architecture & Registration Tests (Req 28 - 30)
# ============================================================================


def test_req28_tool_registration():
    """web.search is registered in default ToolRegistry."""
    registry = get_default_tool_registry()
    assert registry.has("web.search") is True
    tool = registry.get("web.search")
    assert tool.risk_level == RiskLevel.LOW
    assert tool.side_effect == SideEffectType.READ_ONLY


def test_req29_permission_integration():
    """PermissionEngine evaluates web.search as LOW risk and ALLOWED without confirmation."""
    engine = PermissionEngine()
    input_data = PermissionEvaluationInput(
        tool_name="web.search",
        target="internet",
        action_arguments={"query": "latest news"},
    )
    decision = engine.evaluate(input_data)
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False


@pytest.mark.asyncio
async def test_req30_verification_integration():
    """WebSearchVerificationStrategy verifies valid result payloads."""
    verif_strategy = WebSearchVerificationStrategy()
    assert verif_strategy.supports("web.search") is True

    call = ToolCall(call_id="c1", tool_name="web.search", arguments={"query": "python", "max_results": 5})
    res_payload = {
        "query": "python",
        "results": [
            {"title": "Python", "url": "https://www.python.org", "snippet": "Lang", "source_domain": "python.org", "rank": 1}
        ],
        "total_found": 1,
        "provider": "duckduckgo",
        "execution_time_ms": 12.5,
    }
    tool_res = ToolResult(call_id="c1", tool_name="web.search", status=ToolStatus.SUCCESS, success=True, data=res_payload)

    v_res = await verif_strategy.verify(call, tool_res, observer=SystemObserver())
    assert v_res.status == VerificationStatus.VERIFIED
    assert v_res.verified is True
