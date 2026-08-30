"""Comprehensive Unit and Security Tests for Phase 2.6 File & Folder Search."""

import tempfile
from pathlib import Path

import pytest

from mj.domain.enums import RiskLevel, VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution.models import ExecutionContext
from mj.security.evaluator import PermissionEngine
from mj.security.models import PermissionDecisionType, PermissionEvaluationInput
from mj.tools.registry import ToolRegistry
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.search import (
    FileSearchService,
    InvalidSearchQueryError,
    InvalidSearchScopeError,
    SearchQueryValidator,
    SearchResultDeduplicator,
    SearchResultItem,
    SearchResultRanker,
    SearchResultVerifier,
    SearchScopeNotFoundError,
    SearchScopeResolver,
    WindowsFileSearchProvider,
)
from mj.tools.system.search_files import FindFilesTool, SearchFilesTool
from mj.verification.observer import SystemObserver
from mj.verification.strategies import FileSearchVerificationStrategy


@pytest.fixture
def temp_search_workspace():
    """Create a temporary directory structure for deterministic local filesystem search tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)

        # Create files
        (root / "report.pdf").write_text("report content", encoding="utf-8")
        (root / "report-final.pdf").write_text("final report", encoding="utf-8")
        (root / "annual_report_2026.docx").write_text("annual doc", encoding="utf-8")
        (root / "notes.txt").write_text("notes", encoding="utf-8")
        (root / "data.xlsx").write_text("excel data", encoding="utf-8")

        # Create subdirectories and nested files
        sub = root / "AIQA"
        sub.mkdir()
        (sub / "test_plan.pdf").write_text("test plan", encoding="utf-8")
        (sub / "aiqa_summary.txt").write_text("summary", encoding="utf-8")

        nested = sub / "Archive"
        nested.mkdir()
        (nested / "old_report.pdf").write_text("old", encoding="utf-8")

        yield root


# =========================================================================
# 1. Query Validation Tests (1-9)
# =========================================================================

def test_query_validator_exact_filename():
    validator = SearchQueryValidator()
    q, ext = validator.validate_and_clean("report.pdf")
    assert q == "report.pdf"
    assert ext == ".pdf"


def test_query_validator_partial_filename():
    validator = SearchQueryValidator()
    q, ext = validator.validate_and_clean("report")
    assert q == "report"
    assert ext is None


def test_query_validator_case_insensitive():
    validator = SearchQueryValidator()
    q1, ext1 = validator.validate_and_clean("REPORT.PDF")
    assert q1 == "REPORT.PDF"
    assert ext1 == ".pdf"


def test_query_validator_extension_wildcard():
    validator = SearchQueryValidator()
    q, ext = validator.validate_and_clean("*.pdf")
    assert q == "*"
    assert ext == ".pdf"


def test_query_validator_folder_name_cleaning():
    validator = SearchQueryValidator()
    q, _ = validator.validate_and_clean("AIQA naam ka folder dhundho")
    assert "aiqa" in q.lower()


def test_query_validator_conversational_hindi_stripping():
    validator = SearchQueryValidator()
    q, _ = validator.validate_and_clean("Downloads mein report.pdf dhundho")
    assert "report.pdf" in q


def test_query_validator_empty_query_raises():
    validator = SearchQueryValidator()
    with pytest.raises(InvalidSearchQueryError):
        validator.validate_and_clean("")

    with pytest.raises(InvalidSearchQueryError):
        validator.validate_and_clean("   ")


def test_query_validator_too_long_query_raises():
    validator = SearchQueryValidator()
    with pytest.raises(InvalidSearchQueryError):
        validator.validate_and_clean("a" * 256)


def test_query_validator_forbidden_characters():
    validator = SearchQueryValidator()
    for forbidden in [";", "&", "|", "`", "$", "<", ">", "\n", "\r"]:
        with pytest.raises(InvalidSearchQueryError):
            validator.validate_and_clean(f"report{forbidden}calc")


# =========================================================================
# 2. Scope Resolution Tests (10-17)
# =========================================================================

def test_scope_resolver_known_folders():
    resolver = SearchScopeResolver()
    label, path = resolver.resolve_scope("Downloads")
    assert path.exists()
    assert label == "Downloads"


def test_scope_resolver_desktop():
    resolver = SearchScopeResolver()
    label, path = resolver.resolve_scope("Desktop")
    assert path.exists()
    assert label == "Desktop"


def test_scope_resolver_documents():
    resolver = SearchScopeResolver()
    label, path = resolver.resolve_scope("Documents")
    assert path.exists()
    assert label == "Documents"


def test_scope_resolver_this_pc():
    resolver = SearchScopeResolver()
    label, path = resolver.resolve_scope("This PC")
    assert path.exists()
    assert "Profile" in label or "This PC" in label


def test_scope_resolver_valid_custom_path(temp_search_workspace):
    resolver = SearchScopeResolver()
    _label, path = resolver.resolve_scope(str(temp_search_workspace))
    assert path.resolve() == temp_search_workspace.resolve()


def test_scope_resolver_invalid_path():
    resolver = SearchScopeResolver()
    with pytest.raises(SearchScopeNotFoundError):
        resolver.resolve_scope("Z:/NonExistentPath_xyz123")


def test_scope_resolver_scope_is_file(temp_search_workspace):
    file_path = temp_search_workspace / "report.pdf"
    resolver = SearchScopeResolver()
    with pytest.raises(InvalidSearchScopeError):
        resolver.resolve_scope(str(file_path))


def test_scope_resolver_forbidden_chars():
    resolver = SearchScopeResolver()
    with pytest.raises(InvalidSearchScopeError):
        resolver.resolve_scope("Downloads; calc.exe")


# =========================================================================
# 3. Matching & Ranking Tests (18-22)
# =========================================================================

def test_ranking_exact_matches_first():
    ranker = SearchResultRanker()
    items = [
        SearchResultItem(result_id="1", name="annual_report_2026.pdf", path="C:/1", type="file", extension=".pdf"),
        SearchResultItem(result_id="2", name="report.pdf", path="C:/2", type="file", extension=".pdf"),
        SearchResultItem(result_id="3", name="report-final.pdf", path="C:/3", type="file", extension=".pdf"),
    ]
    ranked = ranker.rank("report.pdf", items)
    assert ranked[0].name == "report.pdf"
    assert ranked[0].confidence == 1.0


def test_ranking_prefix_and_stem():
    ranker = SearchResultRanker()
    items = [
        SearchResultItem(result_id="1", name="other_notes.txt", path="C:/1", type="file", extension=".txt"),
        SearchResultItem(result_id="2", name="report_final.pdf", path="C:/2", type="file", extension=".pdf"),
        SearchResultItem(result_id="3", name="report.docx", path="C:/3", type="file", extension=".docx"),
    ]
    ranked = ranker.rank("report", items)
    # report.docx has exact stem -> 0.95, report_final has prefix -> 0.85
    assert ranked[0].name == "report.docx"
    assert ranked[1].name == "report_final.pdf"


def test_ranking_wildcard_extension():
    ranker = SearchResultRanker()
    items = [
        SearchResultItem(result_id="1", name="notes.txt", path="C:/1", type="file", extension=".txt"),
        SearchResultItem(result_id="2", name="data.xlsx", path="C:/2", type="file", extension=".xlsx"),
        SearchResultItem(result_id="3", name="doc.pdf", path="C:/3", type="file", extension=".pdf"),
    ]
    ranked = ranker.rank("*.pdf", items)
    assert ranked[0].name == "doc.pdf"
    assert ranked[0].confidence == 0.90


def test_ranking_deterministic_ordering():
    ranker = SearchResultRanker()
    items = [
        SearchResultItem(result_id="1", name="beta.pdf", path="C:/beta.pdf", type="file", extension=".pdf"),
        SearchResultItem(result_id="2", name="alpha.pdf", path="C:/alpha.pdf", type="file", extension=".pdf"),
    ]
    ranked1 = ranker.rank("*.pdf", items)
    ranked2 = ranker.rank("*.pdf", items)
    assert [r.name for r in ranked1] == [r.name for r in ranked2]
    assert ranked1[0].name == "alpha.pdf"


# =========================================================================
# 4. Deduplication Tests (23-25)
# =========================================================================

def test_deduplicator_removes_duplicate_paths():
    dedup = SearchResultDeduplicator()
    items = [
        SearchResultItem(result_id="1", name="report.pdf", path="C:/Users/Test/report.pdf", type="file", confidence=0.7),
        SearchResultItem(result_id="2", name="report.pdf", path="C:/Users/Test/report.pdf", type="file", confidence=0.95),
    ]
    deduped = dedup.deduplicate(items)
    assert len(deduped) == 1
    assert deduped[0].confidence == 0.95


def test_deduplicator_case_insensitive_path():
    dedup = SearchResultDeduplicator()
    items = [
        SearchResultItem(result_id="1", name="report.pdf", path="c:/users/test/report.pdf", type="file", confidence=0.8),
        SearchResultItem(result_id="2", name="REPORT.PDF", path="C:/USERS/TEST/REPORT.PDF", type="file", confidence=0.9),
    ]
    deduped = dedup.deduplicate(items)
    assert len(deduped) == 1
    assert deduped[0].confidence == 0.9


# =========================================================================
# 5. Verification Tests (26-29)
# =========================================================================

def test_verifier_filters_nonexistent_paths(temp_search_workspace):
    verifier = SearchResultVerifier()
    real_file = temp_search_workspace / "report.pdf"
    fake_file = temp_search_workspace / "ghost.pdf"

    items = [
        SearchResultItem(result_id="1", name="report.pdf", path=str(real_file), type="file"),
        SearchResultItem(result_id="2", name="ghost.pdf", path=str(fake_file), type="file"),
    ]
    verified = verifier.verify_items(items, filter_missing=True)
    assert len(verified) == 1
    assert verified[0].name == "report.pdf"
    assert verified[0].verified is True


def test_verifier_type_mismatch_dropped(temp_search_workspace):
    verifier = SearchResultVerifier()
    real_dir = temp_search_workspace / "AIQA"

    # Claiming directory is a file
    items = [
        SearchResultItem(result_id="1", name="AIQA", path=str(real_dir), type="file"),
    ]
    verified = verifier.verify_items(items, filter_missing=True)
    assert len(verified) == 0


# =========================================================================
# 6. WindowsFileSearchProvider Real Local Search Tests (30-33)
# =========================================================================

@pytest.mark.asyncio
async def test_windows_search_provider_finds_files(temp_search_workspace):
    provider = WindowsFileSearchProvider()
    results = await provider.search(
        root_path=temp_search_workspace,
        query="report",
        file_type="file",
    )
    names = [r.name for r in results]
    assert "report.pdf" in names
    assert "report-final.pdf" in names
    assert "annual_report_2026.docx" in names


@pytest.mark.asyncio
async def test_windows_search_provider_extension_filter(temp_search_workspace):
    provider = WindowsFileSearchProvider()
    results = await provider.search(
        root_path=temp_search_workspace,
        query="*",
        extension=".xlsx",
    )
    assert len(results) == 1
    assert results[0].name == "data.xlsx"


@pytest.mark.asyncio
async def test_windows_search_provider_folder_search(temp_search_workspace):
    provider = WindowsFileSearchProvider()
    results = await provider.search(
        root_path=temp_search_workspace,
        query="AIQA",
        file_type="folder",
    )
    assert len(results) == 1
    assert results[0].name == "AIQA"
    assert results[0].type == "folder"


# =========================================================================
# 7. FileSearchService Integration Tests (34-37)
# =========================================================================

@pytest.mark.asyncio
async def test_search_service_full_flow(temp_search_workspace):
    service = FileSearchService()
    payload = await service.search(
        query="report",
        scope=str(temp_search_workspace),
        file_type="file",
        limit=10,
    )
    assert payload.total_matches >= 3
    assert payload.returned_matches <= 10
    assert payload.results[0].name == "report.pdf"  # Highest rank


@pytest.mark.asyncio
async def test_search_service_truncation(temp_search_workspace):
    service = FileSearchService()
    payload = await service.search(
        query="*",
        scope=str(temp_search_workspace),
        limit=2,
    )
    assert payload.returned_matches == 2
    assert payload.truncated is True


@pytest.mark.asyncio
async def test_search_service_dry_run():
    service = FileSearchService()
    payload = await service.search(
        query="report.pdf",
        scope="Downloads",
        dry_run=True,
    )
    assert payload.returned_matches == 0
    assert payload.results == []


# =========================================================================
# 8. Tool Execution & Permissions (38-42)
# =========================================================================

@pytest.mark.asyncio
async def test_search_files_tool_execution(temp_search_workspace):
    tool = SearchFilesTool()
    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(
        context=ctx,
        arguments={"query": "report.pdf", "scope": str(temp_search_workspace)},
    )
    assert "results" in res
    assert res["total_matches"] >= 1
    assert res["results"][0]["name"] == "report.pdf"


@pytest.mark.asyncio
async def test_find_files_tool_alias(temp_search_workspace):
    tool = FindFilesTool()
    ctx = ExecutionContext(request_id="req_1", session_id="s_1")
    res = await tool.execute(
        context=ctx,
        arguments={"query": "data.xlsx", "scope": str(temp_search_workspace)},
    )
    assert res["total_matches"] == 1
    assert res["results"][0]["name"] == "data.xlsx"


def test_permission_engine_allows_search_without_confirmation():
    perm = PermissionEngine()
    decision = perm.evaluate(
        PermissionEvaluationInput(
            tool_name="system.search_files",
            target="report.pdf",
            action_arguments={"query": "report.pdf", "scope": "Downloads"},
        )
    )
    assert decision.decision == PermissionDecisionType.ALLOW
    assert decision.risk_level == RiskLevel.LOW
    assert decision.requires_confirmation is False


def test_tool_registry_contains_search_tools():
    reg = ToolRegistry()
    search_tool = SearchFilesTool()
    find_tool = FindFilesTool()
    reg.register(search_tool)
    reg.register(find_tool)

    assert reg.has("system.search_files")
    assert reg.has("system.find_files")
    assert reg.get("system.search_files") is search_tool


# =========================================================================
# 9. Verification Engine & Strategy Tests (43-45)
# =========================================================================

@pytest.mark.asyncio
async def test_search_verification_strategy_success(temp_search_workspace):
    strategy = FileSearchVerificationStrategy()
    observer = SystemObserver()

    real_path = str(temp_search_workspace / "report.pdf")
    tool_call = ToolCall(
        call_id="call_1",
        tool_name="system.search_files",
        arguments={"query": "report.pdf", "scope": "Downloads"},
    )
    tool_result = ToolResult(
        call_id="call_1",
        tool_name="system.search_files",
        success=True,
        data={
            "results": [{"result_id": "1", "name": "report.pdf", "path": real_path, "type": "file"}],
            "returned_matches": 1,
        },
    )

    verif = await strategy.verify(tool_call, tool_result, observer)
    assert verif.status == VerificationStatus.VERIFIED
    assert verif.verified is True


@pytest.mark.asyncio
async def test_search_verification_strategy_missing_path_fails(temp_search_workspace):
    strategy = FileSearchVerificationStrategy()
    observer = SystemObserver()

    ghost_path = str(temp_search_workspace / "non_existent_ghost.pdf")
    tool_call = ToolCall(
        call_id="call_1",
        tool_name="system.search_files",
        arguments={"query": "ghost.pdf", "scope": "Downloads"},
    )
    tool_result = ToolResult(
        call_id="call_1",
        tool_name="system.search_files",
        success=True,
        data={
            "results": [{"result_id": "1", "name": "ghost.pdf", "path": ghost_path, "type": "file"}],
            "returned_matches": 1,
        },
    )

    verif = await strategy.verify(tool_call, tool_result, observer)
    assert verif.status == VerificationStatus.FAILED


# =========================================================================
# 10. Fake System Adapter Tests (46-47)
# =========================================================================

@pytest.mark.asyncio
async def test_fake_system_adapter_search_files():
    adapter = FakeSystemAdapter()
    result = await adapter.search_files(query="report", root_path="Downloads")
    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.data["query"] == "report"
    assert len(result.data["results"]) == 1
