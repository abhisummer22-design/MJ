"""A destructive action that arrives over HTTP has to be confirmed like any other one.

`POST /system/files/operations` used to call the file service directly, so `{"operation": "delete"}` removed a
file over HTTP with no policy evaluation and nothing to approve: the exact request the assistant stops and asks
about went straight through when it arrived by HTTP instead. Refusing it outright was safe but took the
capability away rather than adding the guard that was missing, so the guard is here.

Why a stored Task and not just an unanswered confirmation
--------------------------------------------------------
Nothing new is built. `ConfirmationService`, the sweeper, the approve/reject routes, the events and the expiry
are all used exactly as the agent's own confirmations use them. What was missing is the other half - the part
that carries an approved action out.

An agent confirmation is a question raised by a stored `Task`, and approving it resumes that `Task`
(`ConfirmationFlow._run_approved`, which returns immediately for a confirmation with no task behind it: an HTTP
request has none). So a confirmation raised here and nothing else would be a row that can be approved and then
never does anything - the same silent no-op the agent path had before `ConfirmationFlow` was written.

So the piece supplied here is the one the agent already supplies: a stored one-step `Task` holding exactly this
call. Approval then runs the ordinary path - `ConfirmationFlow` loads the task and hands it to the same
`AgentLoop`, `PermissionEngine` and `validate_confirmation_binding` that an approval from the chat goes through -
so an approval is bound to this tool, this target, this operation, this source and this destination
(`mj/security/confirmation.py`, steps 3 to 6), cannot be replayed for a different one, and cannot be replayed at
all, because the answer has to be the `APPROVED` row itself and a second answer on it is an illegal transition.

The step is held rather than run for the same reason the agent holds it: `AgentLoop` re-checks permission before
executing, so a stored task that nobody approves cannot be made to run by resuming or retrying it either.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mj.confirmation.models import ConfirmationCreateRequest, ConfirmationItem
from mj.confirmation.service import ConfirmationService
from mj.domain.enums import RiskLevel, TaskStatus
from mj.domain.task import Task, TaskStep
from mj.domain.tool import ToolCall

logger = logging.getLogger("mj.confirmation.http_gate")

HTTP_SESSION_ID = "http-api"
"""Which chat session an action that arrived over HTTP belongs to.

A session of its own, because the caller has none and the alternative is worse: borrowing a real one would let
a reply about this ("that file was deleted") be dropped or delayed behind whoever is talking to MJ at the time,
or land in the middle of their turn. Its own name cannot be busy, and nothing is written into a conversation that
never asked for the work.
"""

CONFIRMATION_WINDOW_SECONDS = 300
"""How long the question stays answerable: the same window an agent confirmation gets."""


class ConfirmationUnavailableError(RuntimeError):
    """The question could not be recorded, so nothing can honestly be promised about approving it."""


class PendingConfirmation(BaseModel):
    """What an endpoint answers with while the operation it was asked for waits to be approved."""

    status: str = Field(
        default="AWAITING_CONFIRMATION",
        description="The operation has NOT been carried out; it is held until its confirmation is approved.",
    )
    operation: str = Field(..., description="The operation that was requested")
    source: str = Field(..., description="The path the operation was requested on")
    destination: str | None = Field(default=None, description="The destination, for the operations that take one")
    confirmation_id: str = Field(..., description="Approve or reject this through /confirmations/{id}")
    confirmation_url: str = Field(..., description="Where to read this confirmation, approve or reject it")
    expires_at: datetime | None = Field(default=None, description="After this the confirmation cannot be approved")
    message: str = Field(..., description="What is being asked, in plain words")


def step_target(arguments: dict[str, Any]) -> str:
    """The target `AgentLoop` will read out of this call, and so the one an approval is bound to.

    The loop picks it in this order (destination, target, source, path, application, else `system_target`), and
    `validate_confirmation_binding` compares that with the confirmation's target, so both sides have to agree or a
    correct approval is refused as a mismatch. This follows the loop rather than the loop following it, so the
    two cannot drift. A delete has no destination, which is the case that matters: its target is the source.
    """
    for key in ("destination", "target", "source", "path", "application"):
        value = arguments.get(key)
        if value:
            return str(value)
    return "system_target"


async def raise_confirmation(
    *,
    db: AsyncSession,
    tool_name: str,
    arguments: dict[str, Any],
    title: str,
    description: str,
    user_request: str,
    risk_level: RiskLevel = RiskLevel.HIGH,
    target: str | None = None,
    session_id: str = HTTP_SESSION_ID,
    expires_in_seconds: int = CONFIRMATION_WINDOW_SECONDS,
) -> ConfirmationItem:
    """Put one call on hold as a stored task and raise the confirmation that guards it.

    The step's arguments are the call itself, and the confirmation carries the same ones, so what the user is
    asked about and what an approval would run are the same text. Nothing is executed here.

    Raises `ConfirmationUnavailableError` if either half could not be written: an approval for a confirmation that
    was never recorded would be a promise nothing could keep, so the caller must refuse the operation instead.
    """
    # Imported here, not at the top: `mj.agent.task_store` pulls in the agent package, which reaches the
    # confirmation models on the way, and this module is imported from the confirmation package's own
    # __init__. The agent's confirmation write does the same thing for the same reason.
    from mj.agent.task_store import cancel_task, save_task

    task_id = f"task_{uuid.uuid4().hex[:8]}"
    step_id = "step_1"

    step = TaskStep(
        step_id=step_id,
        task_id=task_id,
        sequence=0,
        description=title,
        tool_call=ToolCall(
            call_id=f"call_{uuid.uuid4().hex[:8]}",
            tool_name=tool_name,
            arguments=dict(arguments),
            task_id=task_id,
            step_id=step_id,
        ),
    )
    task = Task(
        task_id=task_id,
        session_id=session_id,
        user_request=user_request,
        steps=[step],
        current_step_id=step_id,
    )

    # AWAITING_CONFIRMATION, not RUNNING: a RUNNING task belongs to a live process, so the next start-up would
    # reconcile it as interrupted and fail it, taking the approved action with it. Same reason as the agent's.
    if not await save_task(task, TaskStatus.AWAITING_CONFIRMATION, summary=description):
        raise ConfirmationUnavailableError(f"the action could not be put on hold for confirmation ({task_id})")

    try:
        return await ConfirmationService(db).request_confirmation(
            ConfirmationCreateRequest(
                tool_name=tool_name,
                risk_level=risk_level,
                title=title,
                description=description,
                target=target or step_target(arguments),
                arguments=arguments,
                task_id=task_id,
                step_id=step_id,
                expires_in_seconds=expires_in_seconds,
                metadata={"origin": "http", "session_id": session_id},
            ),
            confirmation_id=f"conf_{uuid.uuid4().hex[:8]}",
        )
    except Exception:
        # The task is now recorded as waiting for an answer that can never be given, so it must not be left
        # waiting: a leftover AWAITING_CONFIRMATION row is a question no one can answer.
        await cancel_task(task_id, reason="The confirmation for it could not be recorded.")
        raise