"""Session log viewing endpoint.

The engine's own stdout is discarded by the desktop app that spawns it, so the session
log file is the only place runtime diagnostics survive. This exposes its tail to the UI
so the user can see what MJ actually did without opening a file manually.
"""

import os
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from mj.core.config import Settings, get_settings
from mj.security.auth import require_auth

router = APIRouter(tags=["logs"], dependencies=[Depends(require_auth)])

DEFAULT_LINES = 300
MAX_LINES = 2000
# When filtering, scan a wider window than we return - a rare event (an error, one tool
# call) is usually further back than the last few hundred lines.
FILTER_SCAN_LINES = 20000
_READ_CHUNK_BYTES = 64 * 1024


def get_current_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


class SessionLogResponse(BaseModel):
    """Tail of the session log file."""

    path: str = Field(..., description="Path of the log file that was read")
    exists: bool = Field(..., description="Whether the log file exists yet")
    lines: list[str] = Field(default_factory=list, description="Log lines, oldest first")
    returned: int = Field(default=0, description="Number of lines returned")
    filtered: bool = Field(default=False, description="Whether a substring filter was applied")


def read_tail_lines(path: Path, max_lines: int) -> list[str]:
    """Return the last `max_lines` lines of a file without reading the whole thing.

    The session log grows continuously across runs, so reading it end-to-end just to
    show the last screenful would get slower every day the app is used.
    """
    if not path.exists() or not path.is_file():
        return []

    buffer = b""
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        while pos > 0 and buffer.count(b"\n") <= max_lines:
            step = min(_READ_CHUNK_BYTES, pos)
            pos -= step
            fh.seek(pos)
            buffer = fh.read(step) + buffer

    lines = [line for line in buffer.decode("utf-8", errors="replace").splitlines() if line.strip()]
    return lines[-max_lines:]


@router.get("/logs/session", response_model=SessionLogResponse)
async def get_session_logs(
    settings: Annotated[Settings, Depends(get_current_settings)],
    lines: Annotated[int, Query(ge=1, le=MAX_LINES, description="How many lines to return")] = DEFAULT_LINES,
    contains: Annotated[
        str | None,
        Query(max_length=200, description="Only lines containing any of these comma-separated terms"),
    ] = None,
) -> SessionLogResponse:
    """Return the tail of the engine session log, optionally filtered."""
    path = Path(settings.SESSION_LOG_PATH)
    # Comma-separated terms, OR-matched: one concept rarely has one spelling in this log
    # (a failed step logs status=FAILED, a failed subsystem logs *_ERROR), so a single
    # substring can't select "everything that went wrong".
    terms = [term.strip().lower() for term in (contains or "").split(",") if term.strip()]

    scan_lines = FILTER_SCAN_LINES if terms else lines
    tail = read_tail_lines(path, scan_lines)

    if terms:
        tail = [line for line in tail if any(term in line.lower() for term in terms)]

    result = tail[-lines:]
    return SessionLogResponse(
        path=str(path),
        exists=path.exists(),
        lines=result,
        returned=len(result),
        filtered=bool(terms),
    )
