"""Data models, DTOs, and schemas for Web Search capability (Phase 2.15)."""

from datetime import datetime
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from mj.domain.common import utc_now


class SafeSearchLevel(str, Enum):
    """SafeSearch content filtering levels."""

    STRICT = "strict"
    MODERATE = "moderate"
    OFF = "off"


class WebSearchArgs(BaseModel):
    """Structured input parameters for Web Search tool."""

    query: str = Field(..., min_length=1, max_length=500, description="Search query string")
    max_results: int = Field(default=5, ge=1, le=20, description="Maximum number of search results to return (1-20)")
    safe_search: SafeSearchLevel = Field(default=SafeSearchLevel.MODERATE, description="SafeSearch filtering level")
    domain_restriction: str | None = Field(
        default=None,
        description="Optional domain to restrict results to (e.g. 'docs.python.org', 'wikipedia.org')",
    )
    language: str | None = Field(default=None, description="Optional language code (e.g. 'en', 'hi')")
    region: str | None = Field(default=None, description="Optional region code (e.g. 'us-en', 'in-en')")

    @field_validator("query")
    @classmethod
    def validate_query_not_empty(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Search query cannot be empty or whitespace only.")
        if len(clean) > 500:
            raise ValueError("Search query exceeds maximum allowed length of 500 characters.")
        return clean

    @field_validator("domain_restriction")
    @classmethod
    def validate_domain(cls, v: str | None) -> str | None:
        if v is None:
            return None
        clean = v.strip().lower()
        if clean.startswith(("http://", "https://")):
            clean = urlparse(clean).netloc
        if not clean:
            return None
        return clean


class SearchResultItem(BaseModel):
    """Individual web search result entry with rich metadata and provenance."""

    title: str = Field(..., description="Webpage title")
    url: str = Field(..., description="Target webpage URL")
    snippet: str = Field(..., description="Text summary snippet from webpage")
    source_domain: str = Field(..., description="Domain name of the source website")
    rank: int = Field(..., ge=1, description="1-indexed ranking position in results")
    score: float | None = Field(default=None, description="Normalized relevance score if calculated")
    published_at: str | None = Field(default=None, description="Published date string if provided by source")
    retrieved_at: datetime = Field(default_factory=utc_now, description="Timestamp when result was retrieved")


class WebSearchResultData(BaseModel):
    """Normalized output data payload for Web Search tool."""

    query: str = Field(..., description="Query that was searched")
    results: list[SearchResultItem] = Field(default_factory=list, description="Ranked, deduplicated search results")
    total_found: int = Field(..., ge=0, description="Number of results found")
    provider: str = Field(..., description="Search provider name (e.g. 'duckduckgo')")
    execution_time_ms: float = Field(..., ge=0.0, description="Search execution duration in milliseconds")
    status: str = Field(default="COMPLETED", description="Execution status: COMPLETED, EMPTY, FAILED")
    verified: bool = Field(default=True, description="Whether search results were verified against safety policies")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of search execution")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary provider metadata")
