"""Logging setup and correlation ID context management."""

import logging
from contextvars import ContextVar

# Request correlation ID context variable for structured logging
request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)


class StructuredLogFormatter(logging.Formatter):
    """Custom formatter including log level, logger name, request_id, and message."""

    def format(self, record: logging.LogRecord) -> str:
        req_id = request_id_ctx.get()
        if req_id:
            record.request_id_str = f" [request_id={req_id}]"
        else:
            record.request_id_str = ""
        return super().format(record)


def setup_logging(log_level: str = "INFO") -> None:
    """Configure standard root logging format and level."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    formatter = StructuredLogFormatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s%(request_id_str)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Avoid duplicate handlers if already configured
    if not any(isinstance(h, logging.StreamHandler) for h in root_logger.handlers):
        root_logger.addHandler(handler)
    else:
        root_logger.handlers = [handler]


def get_logger(name: str) -> logging.Logger:
    """Return a logger instance for the given module name."""
    return logging.getLogger(name)
