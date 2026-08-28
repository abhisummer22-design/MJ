"""API route module exports."""

from mj.api.routes.health import router as health_router
from mj.api.routes.status import router as status_router

__all__ = ["health_router", "status_router"]
