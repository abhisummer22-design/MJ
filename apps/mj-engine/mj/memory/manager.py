"""MemoryManager orchestrating extraction, validation, and AI context retrieval."""

from functools import lru_cache
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.domain.enums import MemoryCategory
from mj.memory.extractor import MemoryExtractor
from mj.memory.models import MemoryCandidate, MemorySource
from mj.memory.service import MemoryService
from mj.persistence.models.memory import MemoryRecord


class MemoryManager:
    """High-level coordinator for long-term memory operations."""

    def __init__(self, extractor: MemoryExtractor | None = None) -> None:
        self.extractor = extractor or MemoryExtractor()

    def capture_candidate(
        self,
        text: str,
        source: MemorySource = MemorySource.USER_EXPLICIT,
        previous_text: str | None = None,
    ) -> MemoryCandidate | None:
        """Extract a potential MemoryCandidate from raw user text.

        `previous_text` is what the user said just before: a bare "remember this" asks to keep that.
        """
        return self.extractor.extract_candidate(text=text, source=source, previous_text=previous_text)

    async def process_explicit_memory(
        self,
        text: str,
        db: AsyncSession,
        source: MemorySource = MemorySource.USER_EXPLICIT,
        previous_text: str | None = None,
    ) -> tuple[MemoryRecord | None, str]:
        """Attempt to extract, validate, and persist an explicit user memory request."""
        candidate = self.capture_candidate(text=text, source=source, previous_text=previous_text)
        if not candidate:
            return None, "NO_MEMORY_INTENT"

        service = MemoryService(db)
        return await service.remember(candidate)

    async def get_memory_context(
        self,
        query: str,
        db: AsyncSession,
        category: MemoryCategory | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Retrieve concise, structured memory items ready for future reasoning injection."""
        service = MemoryService(db)
        records = await service.retrieve_relevant(query=query, category=category, limit=limit)
        return [
            {
                "memory_id": r.id,
                "category": r.category,
                "content": r.content,
                "importance": r.importance,
                "source": r.source,
                "confidence": r.confidence,
                "updated_at": r.updated_at.isoformat(),
            }
            for r in records
        ]

    async def forget_by_id(self, memory_id: str, db: AsyncSession) -> bool:
        """Soft-delete memory by ID."""
        service = MemoryService(db)
        return await service.forget(memory_id)

    async def cleanup_expired(self, db: AsyncSession) -> int:
        """Deactivate expired memories."""
        service = MemoryService(db)
        return await service.cleanup_expired()


@lru_cache
def get_memory_manager() -> MemoryManager:
    """Return cached singleton instance of MemoryManager."""
    return MemoryManager()
