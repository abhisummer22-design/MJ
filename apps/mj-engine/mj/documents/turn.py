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

import os
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.config import Settings
from mj.core.logging import get_logger
from mj.documents.models import DocumentSearchOutcome
from mj.documents.retrieval import DocumentRetriever

logger = get_logger("mj.documents.turn")


def _warn_about_unusable_roots(roots: Sequence[Path]) -> None:
    """Say which configured roots cannot be read, without failing the turn over it.

    A root that does not exist, is a file, or is a folder this process cannot list matches no
    document, so retrieval simply returns less. Left silent that reads exactly like a corpus with
    nothing worth citing in it - which is the answer a user has no way to tell from the one they
    actually wanted. Logged once a minute at most, because a bad setting is bad on every message and
    a line per keystroke would train the user to ignore the log.
    """
    global _last_unusable_root_warning

    now = time.monotonic()
    unusable: list[str] = []
    for root in roots:
        try:
            readable = root.is_dir() and os.access(root, os.R_OK)
        except OSError:
            readable = False
        if not readable:
            unusable.append(str(root))
    if not unusable or now - _last_unusable_root_warning < _UNUSABLE_ROOT_WARNING_SECONDS:
        return
    _last_unusable_root_warning = now
    logger.warning(
        "%d configured document root(s) cannot be read and contribute nothing: %s. "
        "Check DOCUMENT_ROOTS; the other roots still work.",
        len(unusable),
        ", ".join(unusable),
    )


_last_unusable_root_warning = float("-inf")
_UNUSABLE_ROOT_WARNING_SECONDS = 60.0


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

    roots = settings.document_root_paths
    if not roots:
        # No roots configured means no corpus by definition. Said plainly, so an unconfigured MJ is
        # distinguishable from one whose index quietly stopped matching anything.
        return DocumentSearchOutcome("DOCUMENTS_NOT_CONFIGURED"), []

    _warn_about_unusable_roots(roots)

    try:
        # The roots are handed over rather than looked up here, so there is exactly one thing that
        # decides what a turn may read: the retriever. This function asks whether RAG is on at all,
        # and the retriever answers what is inside the boundary.
        retriever = DocumentRetriever(db, root_paths=roots)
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