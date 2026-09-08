"""Gmail connection endpoints (Phase 4.1/4.2).

Only the connection lifecycle lives here. Reading, drafting and sending happen through
the agent's tools so they go through the same permission and confirmation path as every
other action - exposing a "send email" HTTP endpoint would be a way around exactly the
confirmation step Phase 4.8 exists to enforce.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mj.core.logging import get_logger
from mj.gmail.errors import GmailError
from mj.gmail.models import GmailConnectionStatus
from mj.gmail.service import GmailService, get_gmail_service
from mj.security.auth import require_auth
from mj.tools.system.capabilities import get_default_capability_registry

logger = get_logger("mj.api.gmail")

router = APIRouter(prefix="/gmail", tags=["gmail"], dependencies=[Depends(require_auth)])


class GmailConnectResponse(BaseModel):
    """Outcome of an authorization attempt."""

    status: GmailConnectionStatus = Field(..., description="Connection state after the attempt")
    error: str | None = Field(default=None, description="Why the attempt failed, if it did")


class GmailDisconnectResponse(BaseModel):
    disconnected: bool = Field(..., description="Whether a stored authorization was removed")
    status: GmailConnectionStatus = Field(..., description="Connection state afterwards")


def get_service() -> GmailService:
    """Return the shared Gmail service."""
    return get_gmail_service()


@router.get("/status", response_model=GmailConnectionStatus)
async def gmail_status(service: Annotated[GmailService, Depends(get_service)]) -> GmailConnectionStatus:
    """Report whether Gmail is set up and connected. Never returns tokens."""
    return service.status()


@router.post("/connect", response_model=GmailConnectResponse)
async def gmail_connect(service: Annotated[GmailService, Depends(get_service)]) -> GmailConnectResponse:
    """Run the OAuth flow: opens the consent page and waits for the user to finish.

    This request stays open for as long as the user takes on Google's consent screen (up
    to the flow's own timeout), because the authorization code only arrives at the end of
    it. The failure case is returned as a normal response rather than an exception: "you
    closed the consent window" is an outcome to show the user, not a server error.
    """
    try:
        status = await service.connect()
    except GmailError as exc:
        logger.warning("Gmail connect failed: %s", exc)
        return GmailConnectResponse(status=service.status(), error=exc.message)

    get_default_capability_registry().refresh_email_availability()
    return GmailConnectResponse(status=status)


@router.post("/disconnect", response_model=GmailDisconnectResponse)
async def gmail_disconnect(service: Annotated[GmailService, Depends(get_service)]) -> GmailDisconnectResponse:
    """Delete the stored authorization.

    This removes MJ's copy. It does not revoke MJ's access on Google's side - only the
    user can do that, from their Google account's third-party access page - so the
    response deliberately does not claim otherwise.
    """
    disconnected = service.disconnect()
    get_default_capability_registry().refresh_email_availability()
    return GmailDisconnectResponse(disconnected=disconnected, status=service.status())
