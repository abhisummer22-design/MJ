"""MJ Engine entry point and FastAPI application setup."""

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mj.api.routes.health import router as health_router
from mj.core.config import get_settings


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    app = FastAPI(
        title="MJ Engine",
        description="Voice-First AI Operating Assistant Backend Engine",
        version="0.1.0",
        debug=settings.DEBUG,
    )

    # Allow local frontend clients (Tauri / Vite dev server)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "tauri://localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(health_router)

    return app


app = create_app()


def start() -> None:
    """Run the application using Uvicorn server."""
    settings = get_settings()
    uvicorn.run(
        "mj.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
    )


if __name__ == "__main__":
    start()
