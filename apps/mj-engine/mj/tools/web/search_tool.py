"""Web Search Tool executing live queries through the agent architecture (Phase 2.15)."""

from typing import Any

from mj.domain.enums import RiskLevel
from mj.execution.models import ExecutionContext
from mj.security.models import SideEffectType
from mj.tools.base import BaseTool
from mj.tools.web.search.models import WebSearchArgs
from mj.tools.web.search.service import WebSearchService


class WebSearchTool(BaseTool):
    """Tool enabling the agent to perform live web research and search queries."""

    name: str = "web.search"
    description: str = (
        "Execute a quick live web search and return text results/answers directly, WITHOUT opening a "
        "visible browser window. Use this by default for 'search for X', questions, news, facts, or "
        "documentation lookups. Do NOT use browser.search unless the user explicitly wants to see a "
        "browser open or continue browsing afterward."
    )
    risk_level: RiskLevel = RiskLevel.LOW
    side_effect: SideEffectType = SideEffectType.READ_ONLY
    args_schema: type[WebSearchArgs] = WebSearchArgs
    default_timeout_seconds: float = 20.0

    def __init__(self, service: WebSearchService | None = None) -> None:
        self.service = service or WebSearchService()

    async def execute(
        self,
        context: ExecutionContext,
        arguments: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute the web search action."""
        args = WebSearchArgs.model_validate(arguments)
        result = await self.service.search(
            query=args.query,
            max_results=args.max_results,
            safe_search=args.safe_search,
            domain_restriction=args.domain_restriction,
            language=args.language,
            region=args.region,
            timeout_seconds=self.default_timeout_seconds,
            dry_run=dry_run,
        )
        return result.model_dump(mode="json")
