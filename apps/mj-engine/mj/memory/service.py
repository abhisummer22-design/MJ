"""Service layer coordinating long-term memory operations, deduplication, and search."""

import asyncio
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.domain.enums import MemoryCategory
from mj.memory.embeddings import get_embedding_service
from mj.memory.models import MemoryCandidate
from mj.memory.policy import evaluate_memory_policy
from mj.memory.scorer import rank_memories
from mj.persistence.models.memory import MemoryRecord
from mj.persistence.models.memory_audit import (
    ACTION_DELETED,
    ACTION_FORGOTTEN,
    ACTION_SUPERSEDED,
    ACTOR_LOCAL_USER,
    ACTOR_MJ,
)
from mj.persistence.repositories.memory_audit_repository import MemoryAuditRepository, snapshot_of
from mj.persistence.repositories.memory_repository import MemoryRepository

# Candidate pool size for ranking. Personal long-term memory is expected to stay in the
# hundreds, not millions, so brute-force scoring the full active set on every query is
# simpler and more correct than a lexical pre-filter that would hide paraphrased matches
# with no shared words from the semantic ranking step entirely.
_CANDIDATE_POOL_LIMIT = 300


async def _embed(text: str) -> list[float] | None:
    """Run the (blocking, synchronous) local embedding model off the event loop.

    MemoryService methods are called from live /chat and /ws request handlers - running
    ONNX inference directly on the event loop would stall every other concurrent
    request and WebSocket connection for the duration of each embed call.
    """
    return await asyncio.to_thread(get_embedding_service().embed, text)


class MemoryService:
    """Core domain service for persistent long-term memory management."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repository = MemoryRepository(db)
        self.audit = MemoryAuditRepository(db)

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
                # Recorded before it is superseded: the old value stops being something MJ uses, and
                # "my browser preference changed" is otherwise unanswerable after the fact.
                await self.audit.record(
                    action=ACTION_SUPERSEDED,
                    memory_id=conflict.id,
                    actor=ACTOR_MJ,
                    source="memory.remember",
                    snapshot_json=snapshot_of(conflict),
                )
                await self.repository.supersede(conflict.id)

        # 4. Persistence
        embedding = await _embed(candidate.content)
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
            embedding=embedding,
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
        """Search active memories by query and return ranked results.

        Ranks the full active candidate pool (not just lexical substring matches) so a
        semantically related memory with no shared words - e.g. querying "what browser
        do I use" against a stored "Primary browser is Chrome" - can still surface via
        embedding similarity, not just exact token overlap.
        """
        cat_str = category.value if category else None
        candidates = await self.repository.list(category=cat_str, status="ACTIVE", limit=_CANDIDATE_POOL_LIMIT)
        query_embedding = await _embed(query)
        return rank_memories(memories=candidates, query=query, limit=limit, query_embedding=query_embedding)

    async def retrieve_relevant(
        self,
        query: str,
        category: MemoryCategory | None = None,
        limit: int = 5,
    ) -> list[MemoryRecord]:
        """Retrieve most relevant memories for AI context injection."""
        return await self.search(query=query, category=category, limit=limit)

    async def update(
        self,
        memory_id: str,
        content: str | None = None,
        importance: float | None = None,
        confidence: float | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> MemoryRecord | None:
        """Update an existing memory record, recomputing its embedding if content changes."""
        embedding = await _embed(content) if content is not None else None
        return await self.repository.update(
            id=memory_id,
            content=content,
            importance=importance,
            confidence=confidence,
            metadata_json=metadata_json,
            embedding=embedding,
        )

    async def forget(
        self,
        memory_id: str,
        *,
        actor: str = ACTOR_LOCAL_USER,
        source: str = "memory.forget",
    ) -> bool:
        """Soft-delete memory by marking its status as FORGOTTEN."""
        record = await self.repository.get(memory_id)
        if not record:
            return False
        await self._audit_removal(
            action=ACTION_FORGOTTEN,
            record=record,
            actor=actor,
            source=source,
        )
        await self.repository.update(id=memory_id, status="FORGOTTEN")
        return True

    async def delete(
        self,
        memory_id: str,
        *,
        actor: str = ACTOR_LOCAL_USER,
        source: str = "memory.delete",
    ) -> bool:
        """Hard delete a memory record.

        The row is gone afterwards, so the audit entry is written first and in the same transaction:
        a memory cannot be removed without a record of it, and if that record cannot be written the
        removal does not happen either. Failing closed is the point - the alternative is the failure
        this log exists to make impossible.
        """
        record = await self.repository.get(memory_id)
        if not record:
            return False
        await self._audit_removal(
            action=ACTION_DELETED,
            record=record,
            actor=actor,
            source=source,
        )
        return await self.repository.delete(memory_id)

    async def _audit_removal(
        self,
        *,
        action: str,
        record: MemoryRecord,
        actor: str,
        source: str,
    ) -> None:
        """Write one append-only entry describing a memory that is about to stop being used."""
        await self.audit.record(
            action=action,
            memory_id=record.id,
            actor=actor,
            source=source,
            snapshot_json=snapshot_of(record),
        )

    async def cleanup_expired(self, now: datetime | None = None) -> int:
        """Deactivate expired memory records."""
        cutoff = now or datetime.now(UTC)
        return await self.repository.cleanup_expired(now=cutoff)
