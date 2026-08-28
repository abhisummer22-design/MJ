"""Health check endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str = Field(default="ok", description="Operational health status")
    service: str = Field(default="mj-engine", description="Backend service identifier")


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    """Return service health status."""
    return HealthResponse(
        status="ok",
        service="mj-engine",
    )
