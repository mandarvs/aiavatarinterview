"""Centralized native Python logging configuration for the My Finance PD backend.

Configures both:
1. A structured console StreamHandler for real-time local development visibility.
2. A RotatingFileHandler writing to `backend/logs/backend.log` (10 MB per file,
   5 backups) so session lifecycles, Vertex AI tool calls, and recording pipeline
   events are preserved for post-mortem debugging and auditability.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Flag preventing duplicate handler attachment if configure_logging() is called
# multiple times (e.g., during uvicorn reloads or pytest imports).
_LOGGING_CONFIGURED = False


def configure_logging(log_dir: Path, level_name: str = "INFO") -> None:
    """Initialize root logging with console + rotating file handlers.

    Args:
        log_dir: Directory where `backend.log` will be created.
        level_name: Standard Python logging level name (e.g., "DEBUG", "INFO").
    """
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED:
        return

    # Ensure the target log directory exists before opening RotatingFileHandler.
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file_path = log_dir / "backend.log"

    numeric_level = getattr(logging, level_name.upper(), logging.INFO)

    # Consistent ISO-like timestamp, level, logger name, and message format.
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler writing to stdout so uvicorn and terminal users see logs immediately.
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)

    # Rotating file handler (10 MB max per file, 5 historical backups, UTF-8 encoded
    # to safely persist Devanagari Hindi transcripts and INR currency symbols).
    file_handler = RotatingFileHandler(
        filename=str(log_file_path),
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # Quiet down overly chatty third-party HTTP/WebSocket transport loggers while
    # keeping our own `app.*` loggers at full verbosity.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)

    _LOGGING_CONFIGURED = True
    logging.getLogger(__name__).info(
        "Logging initialized at level=%s; rotating file=%s",
        level_name.upper(),
        log_file_path,
    )
