"""Unit tests for session logging and session ID capture."""

import logging
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mj.core.config import Settings
from mj.core.session_logger import (
    SessionLogFormatter,
    get_session_logger,
    log_session_activity,
    setup_session_logger,
)
from mj.main import create_app
from mj.persistence.database import DatabaseManager, init_database
from mj.persistence.service import PersistenceService


@pytest.fixture
def temp_log_file(tmp_path: Path) -> Path:
    """Provide a temporary log file path."""
    return tmp_path / "logs" / "session.log"


def test_session_log_formatter_safeguard() -> None:
    """Formatter safely defaults missing session_id and event fields."""
    formatter = SessionLogFormatter(fmt="%(session_id)s | %(event)s | %(message)s")
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Test message",
        args=(),
        exc_info=None,
    )
    formatted = formatter.format(record)
    assert "UNKNOWN | INFO | Test message" == formatted


def test_setup_session_logger_creates_directory_and_file(temp_log_file: Path) -> None:
    """setup_session_logger creates parent directory and attaches file handler."""
    logger = setup_session_logger(str(temp_log_file))
    assert logger.name == "mj.session"
    assert not logger.propagate
    assert temp_log_file.parent.exists()

    log_session_activity(
        session_id="test-session-001",
        event="SESSION_CREATED",
        details="status=ACTIVE",
        log_file_path=str(temp_log_file),
    )

    # Flush handlers
    for handler in logger.handlers:
        handler.flush()

    assert temp_log_file.exists()
    content = temp_log_file.read_text(encoding="utf-8")
    assert "session_id=test-session-001" in content
    assert "event=SESSION_CREATED" in content
    assert "status=ACTIVE" in content


def test_log_session_activity_empty_session_id_ignored(temp_log_file: Path) -> None:
    """Empty or None session_id is not written to the log file."""
    setup_session_logger(str(temp_log_file))
    initial_content = temp_log_file.read_text(encoding="utf-8") if temp_log_file.exists() else ""

    log_session_activity(
        session_id="",
        event="SESSION_CREATED",
        log_file_path=str(temp_log_file),
    )

    new_content = temp_log_file.read_text(encoding="utf-8") if temp_log_file.exists() else ""
    assert new_content == initial_content


def test_log_session_activity_with_extra_data(temp_log_file: Path) -> None:
    """Extra data key-values are included in session log output."""
    setup_session_logger(str(temp_log_file))

    log_session_activity(
        session_id="session-extra-123",
        event="CHAT_MESSAGE",
        details="role=user",
        extra_data={"chars": 42, "ip": "127.0.0.1"},
        log_file_path=str(temp_log_file),
    )

    # Flush handlers
    logger = get_session_logger()
    for h in logger.handlers:
        h.flush()

    content = temp_log_file.read_text(encoding="utf-8")
    assert "session_id=session-extra-123" in content
    assert "event=CHAT_MESSAGE" in content
    assert "role=user" in content
    assert "chars=42 ip=127.0.0.1" in content


@pytest.mark.asyncio
async def test_persistence_service_logs_session_events(tmp_path: Path) -> None:
    """PersistenceService operations log session IDs into the session log."""
    log_file = tmp_path / "logs" / "session.log"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SESSION_LOG_PATH=str(log_file),
    )
    setup_session_logger(str(log_file))
    await init_database(settings)

    db_manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await db_manager.init_db()
    async with db_manager.session() as db:
        service = PersistenceService(db)
        # Create session
        s = await service.create_session(id="sess-persist-1", status="ACTIVE")
        assert s.id == "sess-persist-1"

        # Get or create existing session
        s2 = await service.get_or_create_session(session_id="sess-persist-1")
        assert s2.id == "sess-persist-1"

    # Flush log handlers
    logger = get_session_logger()
    for h in logger.handlers:
        h.flush()

    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "session_id=sess-persist-1" in content
    assert "event=SESSION_CREATED" in content
    assert "event=SESSION_ACCESSED" in content


@pytest.mark.asyncio
async def test_sessions_endpoint_logs_session_id(tmp_path: Path) -> None:
    """GET /sessions/{session_id}/messages logs session access event."""
    log_file = tmp_path / "logs" / "session.log"
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SESSION_LOG_PATH=str(log_file),
    )
    setup_session_logger(str(log_file))
    await init_database(settings)

    app = create_app(settings)
    token = app.state.token_manager.token
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", headers={"X-MJ-Token": token}) as client:
        res = await client.get("/sessions/api-session-xyz/messages")
        assert res.status_code == 200

    # Flush log handlers
    logger = get_session_logger()
    for h in logger.handlers:
        h.flush()

    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "session_id=api-session-xyz" in content
    assert "event=HISTORY_REQUEST" in content
