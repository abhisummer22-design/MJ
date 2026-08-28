"""Service status endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.core.config import Settings, get_settings

router = APIRouter(tags=["status"])


def get_current_settings(request: Request) -> Settings:
    """Extract settings from app.state or fallback to global settings."""
    return getattr(request.app.state, "settings", None) or get_settings()


class StatusResponse(BaseModel):
    """Detailed operational status response schema."""

    service: str = Field(default="mj-engine", description="Backend service identifier")
    environment: str = Field(..., description="Runtime environment (e.g. development, production)")
    status: str = Field(default="ready", description="Overall engine operational readiness")
    ai_configured: bool = Field(..., description="Flag indicating if AI provider endpoint is configured")


@router.get("/status", response_model=StatusResponse)
async def get_status(settings: Annotated[Settings, Depends(get_current_settings)]) -> StatusResponse:
    """Return backend service status without leaking any secrets or credentials."""
    return StatusResponse(
        service="mj-engine",
        environment=settings.APP_ENV,
        status="ready",
        ai_configured=settings.is_ai_configured,
    )
