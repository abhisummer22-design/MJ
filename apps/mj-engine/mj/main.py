"""MJ Engine entry point and FastAPI application setup."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from mj.api.routes.chat import router as chat_router
from mj.api.routes.confirmations import router as confirmations_router
from mj.api.routes.health import router as health_router
from mj.api.routes.logs import router as logs_router
from mj.api.routes.memories import router as memories_router
from mj.api.routes.preferences import router as preferences_router
from mj.api.routes.proactive import router as proactive_router
from mj.api.routes.sessions import router as sessions_router
from mj.api.routes.settings import router as settings_router
from mj.api.routes.status import router as status_router
from mj.api.routes.system import router as system_router
from mj.api.routes.tasks import router as tasks_router
from mj.api.routes.voice_ws import router as voice_ws_router
from mj.api.routes.wake_ws import router as wake_ws_router
from mj.api.routes.web import router as web_router
from mj.api.routes.ws import router as ws_router
from mj.confirmation.sweeper import run_confirmation_sweeper
from mj.core.config import Settings, get_settings
from mj.core.errors import ErrorDetail, ErrorResponse, MJEngineException
from mj.core.logging import get_logger, request_id_ctx, setup_logging
from mj.core.session_logger import setup_session_logger
from mj.persistence import close_database, init_database
from mj.security.auth import SessionTokenManager, get_global_token_manager

logger = get_logger("mj.engine")


class RequestCorrelationMiddleware(BaseHTTPMiddleware):
    """Middleware to manage X-Request-ID and log request timing."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start_time = time.perf_counter()

        # Read or generate Request / Correlation ID
        incoming_id = request.headers.get("X-Request-ID")
        request_id = incoming_id.strip() if incoming_id and incoming_id.strip() else uuid.uuid4().hex
        request.state.request_id = request_id

        # Set context variable for structured logging
        token = request_id_ctx.set(request_id)

        logger.info("Incoming %s %s", request.method, request.url.path)

        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled error processing %s %s", request.method, request.url.path)
            raise
        finally:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            # Reset context variable after request completion
            request_id_ctx.reset(token)

        response.headers["X-Request-ID"] = request_id
        logger.info(
            "Completed %s %s -> %d (%.2fms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response


async def _release_idle_embedding_model(check_interval_seconds: float = 60.0) -> None:
    """Drop the embedding model while nothing is using it.

    It holds ~585MB loaded and reloads in under a second, so an assistant left open all
    day should not keep paying for a feature that is not in use.
    """
    from mj.memory.embeddings import get_embedding_service

    while True:
        await asyncio.sleep(check_interval_seconds)
        try:
            await asyncio.to_thread(get_embedding_service().release_if_idle)
        except Exception:
            logger.warning("Idle embedding release failed", exc_info=True)


async def _warmup_embedding_model() -> None:
    """Load the local semantic-memory embedding model in a background thread.

    Runs off the event loop since fastembed's model load (and first-run download) is
    blocking, synchronous work - awaiting it directly would stall every other request
    the engine could otherwise be serving during startup.
    """
    from mj.memory.embeddings import get_embedding_service

    try:
        await asyncio.to_thread(get_embedding_service().embed, "warmup")
        logger.info("Semantic memory embedding model loaded and ready.")
    except Exception:
        logger.warning("Semantic memory embedding model failed to warm up.", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup and shutdown lifecycles."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    setup_logging(settings.LOG_LEVEL)
    setup_session_logger(settings.SESSION_LOG_PATH)

    # Initialize Session Security Token
    token_mgr: SessionTokenManager = getattr(app.state, "token_manager", None) or get_global_token_manager(settings)
    token_file = token_mgr.write_token_file(settings.SESSION_TOKEN_PATH)

    logger.info("========================================")
    logger.info("Starting %s Engine (%s environment)", settings.APP_NAME, settings.APP_ENV)
    logger.info("Host: %s:%d | Log level: %s", settings.APP_HOST, settings.APP_PORT, settings.LOG_LEVEL)
    logger.info("Session Log: %s", settings.SESSION_LOG_PATH)
    logger.info("Auth Required: %s", settings.REQUIRE_AUTH)
    logger.info("Auth Token File: %s", token_file)
    logger.info("AI Configured: %s", settings.is_ai_configured)
    logger.info("Database: %s", settings.DATABASE_URL.split("@")[-1])  # Log safe DB location
    logger.info("========================================")

    # 1. Initialize SQLite Database Schema
    await init_database(settings)

    # 2. Any task still recorded as running belongs to the process that just died, so
    # mark it resumable rather than leaving it stuck in that state forever.
    from mj.agent.task_store import recover_interrupted_tasks

    await recover_interrupted_tasks()

    # 3. Pre-warm the local semantic-memory embedding model in the background so the
    # first real chat message isn't the one paying the one-time model load cost.
    # Skipped in tests: it downloads/loads an ONNX model, which pytest runs don't need.
    if settings.APP_ENV != "test":
        asyncio.create_task(_warmup_embedding_model())
        asyncio.create_task(_release_idle_embedding_model())

    # 4. Expire the confirmations nobody answered, and let the tasks that were waiting for them go. The first pass
    # also tidies up whatever the previous session left behind. An interval of 0 turns it off (tests, by default).
    sweeper: asyncio.Task[None] | None = None
    if settings.CONFIRMATION_SWEEP_SECONDS > 0:
        sweeper = asyncio.create_task(
            run_confirmation_sweeper(settings.CONFIRMATION_SWEEP_SECONDS, settings=settings),
            name="confirmation-sweeper",
        )
    app.state.confirmation_sweeper = sweeper

    # Yield control to running application
    yield

    # Clean shutdown: stop the sweeper before the database it uses goes away, then DB disposal & token cleanup
    if sweeper is not None:
        sweeper.cancel()
        await asyncio.gather(sweeper, return_exceptions=True)
    await close_database()
    token_mgr.cleanup_token_file()
    logger.info("Shutting down %s Engine... Cleanup complete.", settings.APP_NAME)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_settings = settings or get_settings()

    app = FastAPI(
        title=f"{app_settings.APP_NAME} Engine",
        description="Voice-First AI Operating Assistant Backend Engine",
        version="0.1.0",
        debug=(app_settings.APP_ENV == "development"),
        lifespan=lifespan,
    )

    # Attach settings and session token manager to application state
    app.state.settings = app_settings
    token_mgr = SessionTokenManager(
        token=app_settings.SESSION_TOKEN,
        token_file_path=app_settings.SESSION_TOKEN_PATH,
    )
    app.state.token_manager = token_mgr

    # 1. Request Correlation & Logging Middleware
    app.add_middleware(RequestCorrelationMiddleware)

    # 2. CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 3. Exception Handlers for Centralized Error Format
    @app.exception_handler(MJEngineException)
    async def handle_mj_exception(request: Request, exc: MJEngineException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        payload = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        code_map = {
            404: "NOT_FOUND",
            400: "INVALID_REQUEST",
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            405: "METHOD_NOT_ALLOWED",
        }
        code = code_map.get(exc.status_code, f"HTTP_{exc.status_code}")
        payload = ErrorResponse(
            error=ErrorDetail(
                code=code,
                message=str(exc.detail),
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        payload = ErrorResponse(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message=str(exc),
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.exception("Unhandled server exception: %s", exc)
        payload = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred",
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    # Root index endpoint
    @app.get("/", include_in_schema=False)
    async def root_index() -> dict[str, str]:
        return {
            "service": "mj-engine",
            "status": "ready",
            "ui_url": "http://localhost:1420",
            "docs_url": "/docs",
            "health_url": "/health",
            "status_url": "/status",
            "system_status_url": "/system/status",
        }

    # 4. Register API Routers
    app.include_router(health_router)
    app.include_router(status_router)
    app.include_router(system_router)
    app.include_router(web_router)
    app.include_router(chat_router)
    app.include_router(sessions_router)
    app.include_router(confirmations_router)
    app.include_router(settings_router)
    app.include_router(logs_router)
    app.include_router(tasks_router)
    app.include_router(preferences_router)
    app.include_router(proactive_router)
    app.include_router(memories_router)
    app.include_router(ws_router)
    app.include_router(voice_ws_router)
    app.include_router(wake_ws_router)

    return app


app = create_app()


def start() -> None:
    """Start the application using Uvicorn server."""
    settings = get_settings()
    uvicorn.run(
        "mj.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        log_level=settings.LOG_LEVEL.lower(),
        reload=(settings.APP_ENV == "development"),
    )


if __name__ == "__main__":
    start()
