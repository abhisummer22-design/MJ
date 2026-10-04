"""Finding the passages worth putting in a turn, and refusing the ones that are not.

**The score is a blend, and the weights are measured.** Semantic similarity alone was tried first and
was not good enough: on a labelled 22-query corpus, cosine similarity alone scored two genuinely
answerable questions at 0.19 and 0.20 - below any floor worth having - because each of those passages
covers a whole short document whose other content dilutes the one relevant fact. Adding lexical token
overlap, at the weights below, is what lets a term-heavy query ("which port does the engine use for
the database") reach its own passage.

Measured on that corpus (16 answerable queries, 6 that nothing in it answers), best passage per query:

    semantic weight  floor  answerable retrieved   not-answerable wrongly retrieved
    1.0               0.40   10/16                  0/6
    0.6               0.25   14/16                  0/6
    0.6               0.30   12/16                  0/6     <- chosen

0.6 semantic / 0.4 lexical at a floor of 0.30 retrieves two more answerable questions than
semantic-only-at-0.40 while still admitting none of the six unanswerable ones. A floor of 0.25 would
find two more again, but leaves a 0.007 margin over the worst false positive, which is too thin to
ship; 0.30 leaves 0.057.

**The floor is the important part of this module.** A query with nothing relevant returns nothing. Not
the least-bad chunk - nothing. Two reasons, and the second is the one that matters for safety:

1. A weak passage spends context the conversation needs. The prompt is ~4k tokens against an 8192
   context, so ~1k for passages is already generous.
2. A passage that is not about the question is untrusted text arriving for no reason. It widens the
   surface an injected instruction would have to land on. Refusing weak matches shrinks it.

**This calibration is honest about its own limits.** It is 22 queries over 7 short documents - enough
to rule out a badly-chosen weight, not enough to promise a false-positive rate on someone's real
folder. The two queries it still misses ("what is the printer ip address", "how much does north cost
to run") fail for a structural reason rather than a tuning one: a short document becomes one passage,
and a passage covering Wi-Fi *and* a printer dilutes any single question. More, smaller passages would
fix it; that is a re-chunking decision, not a floor decision, so it is left to the user.
`DOCUMENT_MIN_SIMILARITY` is the dial.

**A chunk with no vector is never retrieved.** If the local model was unavailable when the file was
indexed there is no semantic similarity to compute, and matching on lexical overlap alone over
untrusted documents is the wrong failure mode: shared words are not evidence that a document is about
the question.

**Overlapping passages are never both returned.** Chunks carry an overlap so a sentence straddling a
boundary survives in one of them; two neighbours both matching would otherwise show the same paragraph
twice. Overlap is measured on the recorded character spans, and identical text from two copies of the
same file is dropped by content hash for the same reason.

**No vector index, on purpose.** The corpus is scored in Python, as `MemoryService.search` already does,
because SQLite here has no vector extension and adding one is a dependency the project does not have.
The cost is linear in corpus size per query: a 384-float dot product is ~0.2 ms in pure Python, so
10,000 passages is roughly 2 s per query before the lexical term - too slow at that scale, fine at the
thousands a personal document folder holds. Those are arithmetic estimates, not measurements; if the
corpus reaches tens of thousands of passages, `all_chunks` is the query that would need a real index
behind it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.logging import get_logger
from mj.memory.embeddings import cosine_similarity, get_embedding_service
from mj.memory.scorer import calculate_lexical_overlap
from mj.persistence.repositories.document_repository import DocumentRepository

logger = get_logger("mj.documents.retrieval")

DEFAULT_TOP_K = 3
DEFAULT_MIN_SIMILARITY = 0.30
"""See the module docstring for the measurement and the sweep this came from."""

SEMANTIC_WEIGHT = 0.6
LEXICAL_WEIGHT = 0.4
"""How the two signals combine. Measured, not preferred - see the table above.

Unlike `score_memory_relevance`, nothing else is mixed in: a document chunk has no importance, no
recency and no source-trust weight. A file the user chose to index is uniformly trusted as a source
(trust 1.0), and a chunk's recency is a property of the file, already accounted for by re-indexing.
Adding those terms would copy the memory formula's shape with nothing to put in it.
"""


@dataclass(frozen=True)
class RetrievedPassage:
    """One passage that cleared the floor, with the metadata needed to cite and to delimit it."""

    chunk_id: str
    document_id: str
    source_path: str
    filename: str
    file_type: str
    chunk_index: int
    content: str
    score: float
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    content_hash: str = ""
    truncated: bool = False
    """True if the passage text was cut to fit the per-passage cap. The rendering says so."""

    def as_prompt_item(self) -> dict[str, Any]:
        """The shape handed to the turn, which is also what `render_passages` consumes."""
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "source_path": self.source_path,
            "filename": self.filename,
            "file_type": self.file_type,
            "chunk_index": self.chunk_index,
            "content": self.content,
            "score": self.score,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "truncated": self.truncated,
        }


def overlaps(first: tuple[int, int], second: tuple[int, int]) -> bool:
    """Whether two half-open character spans share at least one character."""
    return first[0] < second[1] and second[0] < first[1]


class DocumentRetriever:
    """Ranks indexed passages against a query."""

    def __init__(self, db: AsyncSession, *, root_path: str | None = None) -> None:
        self.db = db
        self.repository = DocumentRepository(db)
        self.root_path = root_path

    async def has_index(self) -> bool:
        return await self.repository.has_any_files()

    async def retrieve(
        self,
        query: str,
        *,
        top_k: int = DEFAULT_TOP_K,
        min_similarity: float = DEFAULT_MIN_SIMILARITY,
        max_passage_chars: int | None = None,
        max_total_chars: int | None = None,
    ) -> list[RetrievedPassage]:
        """The best passages for `query`, or an empty list when nothing clears the floor.

        `min_similarity` is applied to the blended score, before any post-processing, so nothing can
        raise a passage over the line after the fact.
        """
        if not query or not query.strip() or top_k <= 0:
            return []

        # The one query on the request path: an unindexed MJ must not scan a corpus to find it empty.
        if not await self.has_index():
            return []

        query_vector = await asyncio.to_thread(get_embedding_service().embed, query)
        if query_vector is None:
            # No vector means no floor worth having. Lexical matching over untrusted documents is the
            # wrong fallback, so this returns nothing and says why.
            logger.warning("No query embedding; answering without document context for this turn")
            return []

        candidates = await self.repository.all_chunks(root_path=self.root_path)
        scored: list[tuple[float, Any]] = []
        for record in candidates:
            if not record.embedding:
                # Stored while the local model was unavailable. Lexical overlap alone is not a reason to
                # put an untrusted document in front of the model, so this passage is simply not a
                # candidate until it is re-indexed with a vector.
                continue
            semantic = cosine_similarity(query_vector, record.embedding)
            lexical = calculate_lexical_overlap(query, record.content)
            score = (SEMANTIC_WEIGHT * semantic) + (LEXICAL_WEIGHT * lexical)
            if score < min_similarity:
                continue
            scored.append((score, record))

        scored.sort(key=lambda item: (-item[0], item[1].source_path, item[1].chunk_index))

        passages: list[RetrievedPassage] = []
        kept_spans: dict[str, list[tuple[int, int]]] = {}
        kept_hashes: set[str] = set()
        total_chars = 0

        for similarity, record in scored:
            if len(passages) >= top_k:
                break
            span = (record.char_start, record.char_end)
            previous = kept_spans.setdefault(record.source_path, [])
            # Overlap first, then identical text: a passage whose sentences are already on screen,
            # whether from the neighbour it overlaps with or from a second copy of the same file.
            if any(overlaps(span, seen) for seen in previous):
                continue
            if record.content_hash and record.content_hash in kept_hashes:
                continue
            content = record.content
            truncated = False
            if max_passage_chars is not None and len(content) > max_passage_chars:
                content = content[:max_passage_chars]
                truncated = True
            if max_total_chars is not None and total_chars + len(content) > max_total_chars:
                break

            passages.append(
                RetrievedPassage(
                    chunk_id=record.id,
                    document_id=record.document_id,
                    source_path=record.source_path,
                    filename=record.filename or record.source_path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1],
                    file_type=record.file_type,
                    chunk_index=record.chunk_index,
                    content=content,
                    score=round(similarity, 4),
                    char_start=record.char_start,
                    char_end=record.char_end,
                    line_start=record.line_start,
                    line_end=record.line_end,
                    content_hash=record.content_hash,
                    truncated=truncated,
                )
            )
            previous.append(span)
            if record.content_hash:
                kept_hashes.add(record.content_hash)
            total_chars += len(content)

        return passages