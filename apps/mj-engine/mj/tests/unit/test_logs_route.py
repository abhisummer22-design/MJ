"""Unit tests for the /logs/session endpoint and its tail reader."""

from pathlib import Path

from fastapi.testclient import TestClient

from mj.api.routes.logs import read_tail_lines
from mj.core.config import Settings
from mj.main import create_app


def _client(log_path: Path) -> TestClient:
    settings = Settings(
        APP_NAME="MJ-Logs-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SESSION_LOG_PATH=str(log_path),
    )
    app = create_app(settings=settings)
    return TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token})


def test_read_tail_lines_returns_last_n(tmp_path: Path):
    log = tmp_path / "session.log"
    log.write_text("\n".join(f"line {i}" for i in range(1, 501)), encoding="utf-8")

    tail = read_tail_lines(log, 10)

    assert len(tail) == 10
    assert tail[0] == "line 491"
    assert tail[-1] == "line 500"


def test_read_tail_lines_handles_file_shorter_than_limit(tmp_path: Path):
    log = tmp_path / "session.log"
    log.write_text("only one line", encoding="utf-8")

    assert read_tail_lines(log, 100) == ["only one line"]


def test_read_tail_lines_missing_file_is_empty(tmp_path: Path):
    assert read_tail_lines(tmp_path / "nope.log", 10) == []


def test_read_tail_lines_spans_multiple_read_chunks(tmp_path: Path):
    """A log bigger than one 64KB read must still return the correct final lines."""
    log = tmp_path / "session.log"
    log.write_text("\n".join(f"{i} {'x' * 200}" for i in range(5000)), encoding="utf-8")

    tail = read_tail_lines(log, 3)

    assert len(tail) == 3
    assert tail[-1].startswith("4999 ")


def test_get_session_logs_returns_tail(tmp_path: Path):
    log = tmp_path / "session.log"
    log.write_text("\n".join(f"line {i}" for i in range(1, 51)), encoding="utf-8")

    with _client(log) as client:
        res = client.get("/logs/session", params={"lines": 5})

        assert res.status_code == 200
        body = res.json()
        assert body["exists"] is True
        assert body["returned"] == 5
        assert body["filtered"] is False
        assert body["lines"][-1] == "line 50"


def test_get_session_logs_filters_by_substring(tmp_path: Path):
    log = tmp_path / "session.log"
    log.write_text(
        "event=VOICE_USER_SPEECH | text='hello'\n"
        "event=CHAT_MESSAGE_RECEIVED | len=10\n"
        "event=VOICE_TOOL_CALL | tool=system.open_application",
        encoding="utf-8",
    )

    with _client(log) as client:
        res = client.get("/logs/session", params={"contains": "voice"})

        body = res.json()
        assert body["filtered"] is True
        assert body["returned"] == 2
        assert all("VOICE" in line for line in body["lines"])


def test_get_session_logs_filter_matches_any_comma_separated_term(tmp_path: Path):
    """A failed step logs status=FAILED while a failed subsystem logs *_ERROR - the
    'Errors' filter has to catch both, so terms are OR-matched."""
    log = tmp_path / "session.log"
    log.write_text(
        "event=VOICE_TOOL_RESULT | tool=browser.type status=FAILED\n"
        "event=VOICE_USER_SPEECH | text='hello'\n"
        "event=VOICE_MEMORY_ERROR | phase=capture",
        encoding="utf-8",
    )

    with _client(log) as client:
        body = client.get("/logs/session", params={"contains": "ERROR,FAILED"}).json()

        assert body["returned"] == 2
        assert "FAILED" in body["lines"][0]
        assert "VOICE_MEMORY_ERROR" in body["lines"][1]


def test_get_session_logs_empty_log_is_not_an_error(tmp_path: Path):
    """Startup creates the session log file, so a fresh engine has an empty one -
    that must read back as no lines, not as a failure."""
    with _client(tmp_path / "fresh.log") as client:
        res = client.get("/logs/session")

        assert res.status_code == 200
        body = res.json()
        assert body["lines"] == []
        assert body["returned"] == 0


def test_get_session_logs_requires_auth(tmp_path: Path):
    log = tmp_path / "session.log"
    log.write_text("line", encoding="utf-8")
    settings = Settings(
        APP_NAME="MJ-Logs-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        SESSION_LOG_PATH=str(log),
    )
    app = create_app(settings=settings)

    with TestClient(app) as client:
        assert client.get("/logs/session").status_code == 401
