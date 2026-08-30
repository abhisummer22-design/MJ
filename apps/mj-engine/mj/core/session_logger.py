"""Session logging module capturing session IDs and session lifecycle events."""

import logging
from pathlib import Path
from typing import Any

from mj.core.config import get_settings


class SessionLogFormatter(logging.Formatter):
    """Custom formatter ensuring session_id and event fields are always safely present."""

    def format(self, record: logging.LogRecord) -> str:
        if not hasattr(record, "session_id"):
            record.session_id = "UNKNOWN"
        if not hasattr(record, "event"):
            record.event = "INFO"
        return super().format(record)


def setup_session_logger(log_path: str | None = None) -> logging.Logger:
    """Configure and return dedicated session logger writing to the specified file."""
    target_path = log_path or get_settings().SESSION_LOG_PATH
    path_obj = Path(target_path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("mj.session")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # Remove existing FileHandlers to allow re-configuration or isolation
    logger.handlers = [h for h in logger.handlers if not isinstance(h, logging.FileHandler)]

    formatter = SessionLogFormatter(
        fmt="%(asctime)s | %(levelname)-7s | session_id=%(session_id)s | event=%(event)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(str(path_obj), encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def get_session_logger(log_path: str | None = None) -> logging.Logger:
    """Return the active session logger, initializing if necessary."""
    logger = logging.getLogger("mj.session")
    has_file_handler = any(isinstance(h, logging.FileHandler) for h in logger.handlers)
    if not has_file_handler or log_path is not None:
        return setup_session_logger(log_path)
    return logger


def log_session_activity(
    session_id: str,
    event: str,
    details: str = "",
    extra_data: dict[str, Any] | None = None,
    log_file_path: str | None = None,
) -> None:
    """Record a session event with session_id to the dedicated session log file."""
    if not session_id:
        return

    logger = get_session_logger(log_path=log_file_path)

    parts: list[str] = []
    if details:
        parts.append(details)
    if extra_data:
        kv_pairs = " ".join(f"{k}={v}" for k, v in extra_data.items())
        parts.append(kv_pairs)

    message = " | ".join(parts) if parts else "OK"
    extra = {
        "session_id": session_id,
        "event": event,
    }
    logger.info(message, extra=extra)
