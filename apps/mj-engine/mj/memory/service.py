"""Service layer coordinating long-term memory operations, deduplication, and search."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.domain.enums import MemoryCategory
from mj.memory.models import MemoryCandidate
from mj.memory.policy import evaluate_memory_policy
from mj.memory.scorer import rank_memories
from mj.persistence.models.memory import MemoryRecord
from mj.persistence.repositories.memory_repository import MemoryRepository


class MemoryService:
    """Core domain service for persistent long-term memory management."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repository = MemoryRepository(db)

    async def remember(
        self,
        candidate: MemoryCandidate,
    ) -> tuple[MemoryRecord | None, str]:
        """Validate candidate, check deduplication/conflicts, and store long-term memory."""
        # 1. Policy Evaluation & Security Filter
        is_allowed, reason = evaluate_memory_policy(candidate)
        if not is_allowed:
            return None, reason

        category_str = candidate.category.value

        # 2. Deduplication Check
        existing_dup = await self.repository.find_by_normalized_content(
            normalized_content=candidate.normalized_content,
            category=category_str,
            status="ACTIVE",
        )
        if existing_dup:
            # Refresh timestamp and merge metadata without creating duplicate
            updated = await self.repository.update(
                id=existing_dup.id,
                importance=max(existing_dup.importance, candidate.importance),
                confidence=max(existing_dup.confidence, candidate.confidence),
                metadata_json={**existing_dup.metadata_json, **candidate.metadata},
                expires_at=candidate.expires_at or existing_dup.expires_at,
            )
            return updated, "DEDUPLICATED"

        # 3. Conflict Resolution & Superseding
        if candidate.subject_key:
            conflicts = await self.repository.find_conflicts(
                subject_key=candidate.subject_key,
                category=category_str,
                status="ACTIVE",
            )
            for conflict in conflicts:
                await self.repository.supersede(conflict.id)

        # 4. Persistence
        record = await self.repository.create(
            category=category_str,
            content=candidate.content,
            normalized_content=candidate.normalized_content,
            importance=candidate.importance,
            source=candidate.source.value,
            status="ACTIVE",
            confidence=candidate.confidence,
            subject_key=candidate.subject_key,
            expires_at=candidate.expires_at,
            metadata_json=candidate.metadata,
        )
        return record, "STORED"

    async def get(self, memory_id: str) -> MemoryRecord | None:
        """Retrieve memory by primary key."""
        return await self.repository.get(memory_id)

    async def list_memories(
        self,
        category: MemoryCategory | None = None,
        status: str = "ACTIVE",
        limit: int = 50,
        offset: int = 0,
    ) -> list[MemoryRecord]:
        """List memories filtered by category and status."""
        cat_str = category.value if category else None
        return await self.repository.list(category=cat_str, status=status, limit=limit, offset=offset)

    async def search(
        self,
        query: str,
        category: MemoryCategory | None = None,
        limit: int = 10,
    ) -> list[MemoryRecord]:
        """Search active memories by query and return ranked results."""
        cat_str = category.value if category else None
        raw_results = await self.repository.search(query=query, category=cat_str, status="ACTIVE", limit=50)
        return rank_memories(memories=raw_results, query=query, limit=limit)

    async def retrieve_relevant(
        self,
        query: str,
        category: MemoryCategory | None = None,
        limit: int = 5,
    ) -> list[MemoryRecord]:
        """Retrieve most relevant memories for AI context injection."""
        cat_str = category.value if category else None
        raw_results = await self.repository.search(query=query, category=cat_str, status="ACTIVE", limit=30)
        # If search matches are fewer than limit, supplement with highest-importance active memories
        if len(raw_results) < limit:
            active_top = await self.repository.list(category=cat_str, status="ACTIVE", limit=limit * 2)
            # Combine unique items
            seen_ids = {r.id for r in raw_results}
            for item in active_top:
                if item.id not in seen_ids:
                    raw_results.append(item)
                    seen_ids.add(item.id)

        return rank_memories(memories=raw_results, query=query, limit=limit)

    async def update(
        self,
        memory_id: str,
        content: str | None = None,
        importance: float | None = None,
        confidence: float | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> MemoryRecord | None:
        """Update an existing memory record."""
        return await self.repository.update(
            id=memory_id,
            content=content,
            importance=importance,
            confidence=confidence,
            metadata_json=metadata_json,
        )

    async def forget(self, memory_id: str) -> bool:
        """Soft-delete memory by marking its status as FORGOTTEN."""
        record = await self.repository.get(memory_id)
        if not record:
            return False
        await self.repository.update(id=memory_id, status="FORGOTTEN")
        return True

    async def delete(self, memory_id: str) -> bool:
        """Hard delete a memory record."""
        return await self.repository.delete(memory_id)

    async def cleanup_expired(self, now: datetime | None = None) -> int:
        """Deactivate expired memory records."""
        cutoff = now or datetime.now(UTC)
        return await self.repository.cleanup_expired(now=cutoff)
