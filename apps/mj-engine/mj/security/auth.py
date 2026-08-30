"""Session token authentication manager and FastAPI dependencies for MJ Engine."""

import os
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request, WebSocket, status
from fastapi.security import APIKeyHeader

from mj.core.config import Settings, get_settings
from mj.core.logging import get_logger

logger = get_logger("mj.security.auth")

TOKEN_HEADER_NAME = "X-MJ-Token"
TOKEN_QUERY_PARAM = "token"

api_key_header = APIKeyHeader(name=TOKEN_HEADER_NAME, auto_error=False)


class SessionTokenManager:
    """Manages ephemeral cryptographic session authentication tokens for local IPC and API security."""

    def __init__(self, token: str | None = None, token_file_path: str | Path | None = None) -> None:
        self._token: str = token.strip() if token and token.strip() else secrets.token_urlsafe(32)
        self._token_file_path: Path | None = Path(token_file_path) if token_file_path else None

    @property
    def token(self) -> str:
        """Active session token."""
        return self._token

    def regenerate_token(self) -> str:
        """Regenerate a new cryptographically random session token."""
        self._token = secrets.token_urlsafe(32)
        return self._token

    def set_token(self, token: str) -> None:
        """Explicitly set a session token (e.g. injected via environment)."""
        if not token or not token.strip():
            raise ValueError("Session token cannot be empty.")
        self._token = token.strip()

    def verify_token(self, provided_token: str | None) -> bool:
        """Perform constant-time comparison against current active session token."""
        if not provided_token or not self._token:
            return False
        return secrets.compare_digest(provided_token.strip(), self._token.strip())

    def write_token_file(self, target_path: str | Path | None = None) -> Path:
        """Write session token to local ephemeral file with restricted permissions."""
        path = Path(target_path) if target_path else self._token_file_path
        if not path:
            path = Path("data/.session_token")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self._token, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        self._token_file_path = path
        return path

    def cleanup_token_file(self) -> None:
        """Remove ephemeral token file on shutdown."""
        if self._token_file_path and self._token_file_path.exists():
            try:
                self._token_file_path.unlink()
            except Exception:
                pass


_global_token_manager: SessionTokenManager | None = None


def get_global_token_manager(settings: Settings | None = None) -> SessionTokenManager:
    """Return the global session token manager singleton."""
    global _global_token_manager
    if _global_token_manager is None:
        cfg = settings or get_settings()
        initial_token = getattr(cfg, "SESSION_TOKEN", None)
        token_path = getattr(cfg, "SESSION_TOKEN_PATH", "data/.session_token")
        _global_token_manager = SessionTokenManager(token=initial_token, token_file_path=token_path)
    return _global_token_manager


def get_session_token_manager(request: Request) -> SessionTokenManager:
    """Extract SessionTokenManager from request app state or fallback to global singleton."""
    return getattr(request.app.state, "token_manager", None) or get_global_token_manager()


def extract_token_from_request(request: Request) -> str | None:
    """Extract authentication token from headers or query parameters."""
    # 1. Header X-MJ-Token
    header_val = request.headers.get(TOKEN_HEADER_NAME.lower()) or request.headers.get(TOKEN_HEADER_NAME)
    if header_val and header_val.strip():
        return header_val.strip()

    # 2. Header Authorization: Bearer <token>
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.strip():
        parts = auth_header.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()

    # 3. Query parameter 'token' or 'x_mj_token'
    query_token = request.query_params.get(TOKEN_QUERY_PARAM) or request.query_params.get("x_mj_token")
    if query_token and query_token.strip():
        return query_token.strip()

    return None


async def require_auth(
    request: Request,
    manager: Annotated[SessionTokenManager, Depends(get_session_token_manager)],
) -> str:
    """FastAPI dependency requiring valid ephemeral session token on protected endpoints."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    if not getattr(settings, "REQUIRE_AUTH", True):
        return "auth_disabled"

    token = extract_token_from_request(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token required. Provide 'X-MJ-Token' header.",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    if not manager.verify_token(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    return token


def verify_ws_auth(websocket: WebSocket, manager: SessionTokenManager | None = None) -> bool:
    """Verify WebSocket connection authentication via headers or query parameters."""
    settings: Settings = getattr(websocket.app.state, "settings", None) or get_settings()
    if not getattr(settings, "REQUIRE_AUTH", True):
        return True

    token_mgr = manager or getattr(websocket.app.state, "token_manager", None) or get_global_token_manager()

    # Check headers
    header_token = websocket.headers.get(TOKEN_HEADER_NAME.lower()) or websocket.headers.get(TOKEN_HEADER_NAME)
    if header_token and token_mgr.verify_token(header_token):
        return True

    auth_header = websocket.headers.get("authorization")
    if auth_header:
        parts = auth_header.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer" and token_mgr.verify_token(parts[1]):
            return True

    # Check query params (standard for browser WebSockets)
    query_token = websocket.query_params.get(TOKEN_QUERY_PARAM) or websocket.query_params.get("x_mj_token")
    if query_token and token_mgr.verify_token(query_token):
        return True

    return False
