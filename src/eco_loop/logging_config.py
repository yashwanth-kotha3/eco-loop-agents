"""Application-wide logging setup.

Provides a single :func:`setup_logging` entry point that every service
(FastAPI app, MCP server, EnergyPlus runner, LLM agent, Streamlit dashboard)
calls once at startup. Supports plain console output for local development
and structured JSON output for production/log-aggregation environments.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
from datetime import datetime, timezone
from typing import Any

from eco_loop.config import LogFormat, LoggingSettings

_CONFIGURED = False

_RESERVED_LOG_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__)


class JSONFormatter(logging.Formatter):
    """Renders log records as single-line JSON objects.

    Any extra fields passed via ``logger.info(..., extra={...})`` are merged
    into the output, which lets downstream modules attach structured context
    (e.g. ``zone_name``, ``timestep``, ``run_id``) without string wrangling.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _RESERVED_LOG_RECORD_ATTRS
        }
        payload.update(extras)

        return json.dumps(payload, default=str)


def setup_logging(settings: LoggingSettings) -> None:
    """Configure the root logger according to ``settings``.

    Idempotent: repeated calls (e.g. across module imports in tests) reset
    and reapply handlers rather than stacking duplicates.

    Args:
        settings: Logging configuration, typically ``Settings().logging``.

    Raises:
        OSError: If ``settings.log_dir`` cannot be created.
    """
    global _CONFIGURED

    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    root_logger.setLevel(settings.level.upper())

    formatter: logging.Formatter
    if settings.format is LogFormat.JSON:
        formatter = JSONFormatter()
    else:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OSError(f"Could not create log directory {settings.log_dir!s}: {exc}") from exc

    file_handler = logging.handlers.RotatingFileHandler(
        filename=settings.log_dir / "eco_loop.log",
        maxBytes=settings.max_bytes,
        backupCount=settings.backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    _CONFIGURED = True


def is_configured() -> bool:
    """Return whether :func:`setup_logging` has run at least once in this process."""
    return _CONFIGURED
