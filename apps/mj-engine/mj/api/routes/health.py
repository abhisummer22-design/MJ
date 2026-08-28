"""Health check endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mj.core.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str = Field(default="ok", description="Current operational status")
    service: str = Field(default="mj-engine", description="Service identifier")


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    """Return service health status."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.SERVICE_NAME,
    )
