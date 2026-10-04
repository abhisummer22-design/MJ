"""Running a turn's document retrieval where its failure cannot cost the user their reply.

Modelled on `mj.memory.capture.run_turn_memory`, and for the same reason. On the websocket route the
memory save used to share a transaction with the user's own message, so an exception inside it rolled
back what the user had just said. Retrieval has the same shape and the same hazard: it touches a
database, an embedding model and a corpus, and a user asking a question is not waiting for any of
them to fail.

So this never lets an exception escape. A document index that is unavailable, corrupt, or full costs
the reply its reference passages and nothing else, and it says which of the two happened so that
"there was nothing relevant" stops looking the same from the outside as "the store was broken".

**Clear chat does not touch this.** Nothing here reads conversation history, and nothing here deletes
anything. `clear chat` clears conversation messages; the document index is a separate store with a
separate lifetime, and there is no code path from one to the other. `test_clear_chat_leaves_the_index_alone`
in `test_document_clear_chat_isolation.py` pins that down rather than leaving it to be believed.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.config import Settings
from mj.core.logging import get_logger
from mj.documents.models import DocumentSearchOutcome
from mj.documents.retrieval import DocumentRetriever

logger = get_logger("mj.documents.turn")


async def run_turn_documents(
    *,
    text: str,
    db: AsyncSession,
    settings: Settings,
) -> tuple[DocumentSearchOutcome, list[dict[str, Any]]]:
    """Find the passages this message should be answered with, and report what happened.

    Returns the outcome and the passages, in the same shape `run_turn_memory` does, so both request
    handlers can treat the two halves of a turn's context identically.
    """
    if not settings.DOCUMENT_RAG_ENABLED:
        return DocumentSearchOutcome("DOCUMENTS_DISABLED"), []

    if not settings.document_root_paths:
        # No roots configured means no corpus by definition. Said plainly, so an unconfigured MJ is
        # distinguishable from one whose index quietly stopped matching anything.
        return DocumentSearchOutcome("DOCUMENTS_NOT_CONFIGURED"), []

    try:
        retriever = DocumentRetriever(db)
        passages = await retriever.retrieve(
            text,
            top_k=settings.DOCUMENT_TOP_K,
            min_similarity=settings.DOCUMENT_MIN_SIMILARITY,
            max_passage_chars=settings.DOCUMENT_MAX_PASSAGE_CHARS,
            max_total_chars=settings.DOCUMENT_MAX_PASSAGE_TOTAL_CHARS,
        )
    except Exception as exc:
        logger.exception("Document retrieval failed for this turn")
        return DocumentSearchOutcome("DOCUMENT_RETRIEVAL_FAILED", error=repr(exc)), []

    items = [passage.as_prompt_item() for passage in passages]
    status = "DOCUMENTS_FOUND" if items else "DOCUMENTS_NONE"
    return DocumentSearchOutcome(status, items), items