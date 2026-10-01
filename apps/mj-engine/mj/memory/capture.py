"""Running a turn's memory capture where its outcome cannot be lost, and cannot cost the user their turn.

Both request handlers used to await the save inside the transaction that persisted the user's own
message, and then throw away what came back. A save has seven possible outcomes - a stored record, a
record folded into an equivalent one, nothing because the message never asked for anything, and four
REJECTED_* reasons - and not one of them reached the caller, the logs or the user. A store that had
silently stopped working was indistinguishable from a store with nothing to say, which is how a
long-standing anomaly went unnoticed.

On the websocket route it was worse than silent. The save shared a transaction with the user's
message, so an exception inside it rolled back what the user had just said: the turn was answered
with no trace of the question in the conversation.

So the capture runs here, in a session of its own, and hands the outcome back instead of discarding
it. It never lets a failure escape, because long-term memory is not worth a user's turn - but it says
loudly when it has failed, so "the memory store is broken" and "there was nothing to remember" stop
looking the same from the outside.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mj.core.logging import get_logger
from mj.memory.manager import get_memory_manager
from mj.memory.models import MemorySaveOutcome

logger = get_logger("mj.memory.capture")


async def run_turn_memory(
    *,
    text: str,
    previous_text: str | None,
    capture_enabled: bool,
    db: AsyncSession,
) -> tuple[MemorySaveOutcome, list[dict[str, Any]]]:
    """Capture what this turn asked MJ to keep, and load what it should remember while replying.

    Returns the outcome of the save and the memories to put in the prompt. Both halves are best
    effort: a memory store that is unavailable costs the reply its memory context, never the reply
    and never the message the user sent.

    `db` is expected to be a session opened for this call alone. If the save raises, the session's
    transaction is spent, so the retrieval that follows cannot be trusted either - which is why a
    failed save reports itself rather than being overwritten by the retrieval failure behind it.
    """
    memory_manager = get_memory_manager()

    outcome = MemorySaveOutcome(status="CAPTURE_DISABLED")
    if capture_enabled:
        try:
            record, status = await memory_manager.process_explicit_memory(
                text=text,
                db=db,
                previous_text=previous_text,
            )
            outcome = MemorySaveOutcome(status=status, memory_id=record.id if record else None)
        except Exception as exc:
            # Raised, not returned: the store did not decide against the memory, it could not be reached.
            logger.exception("Long-term memory save failed for this turn")
            outcome = MemorySaveOutcome(status="MEMORY_SAVE_FAILED", error=repr(exc))

    try:
        context = await memory_manager.get_memory_context(query=text, db=db)
    except Exception as exc:
        logger.exception("Long-term memory retrieval failed for this turn")
        context = []
        if not outcome.failed:
            outcome = MemorySaveOutcome(status="MEMORY_RETRIEVAL_FAILED", error=repr(exc))

    return outcome, context
