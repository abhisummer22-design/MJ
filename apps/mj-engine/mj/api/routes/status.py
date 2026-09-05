"""Service status endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.ai import get_ai_provider
from mj.core.config import Settings, get_settings
from mj.security.auth import require_auth

router = APIRouter(tags=["status"], dependencies=[Depends(require_auth)])


def get_current_settings(request: Request) -> Settings:
    """Extract settings from app.state or fallback to global settings."""
    return getattr(request.app.state, "settings", None) or get_settings()


class StatusResponse(BaseModel):
    """Detailed operational status response schema."""

    service: str = Field(default="mj-engine", description="Backend service identifier")
    environment: str = Field(..., description="Runtime environment (e.g. development, production)")
    status: str = Field(default="ready", description="Overall engine operational readiness")
    ai_configured: bool = Field(..., description="Flag indicating if AI provider endpoint is configured")
    ai_reachable: bool = Field(default=False, description="Flag indicating if AI endpoint is currently reachable")


@router.get("/status", response_model=StatusResponse)
async def get_status(settings: Annotated[Settings, Depends(get_current_settings)]) -> StatusResponse:
    """Return backend service status without leaking any secrets or credentials."""
    ai_reachable = False
    if settings.is_ai_configured:
        # Same provider chain real chat requests use (mj.ai.get_ai_provider) - a fallback
        # (Groq/Gemini) being reachable must report the badge as online too, not just the
        # primary self-hosted endpoint.
        provider = get_ai_provider(settings, timeout_override=3)
        health = await provider.health_check()
        ai_reachable = health.reachable

    return StatusResponse(
        service="mj-engine",
        environment=settings.APP_ENV,
        status="ready",
        ai_configured=settings.is_ai_configured,
        ai_reachable=ai_reachable,
    )
