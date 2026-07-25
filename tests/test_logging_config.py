"""Unit tests for eco_loop.logging_config."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from eco_loop.config import LogFormat, LoggingSettings
from eco_loop.logging_config import is_configured, setup_logging


def _read_log_lines(log_dir: Path) -> list[str]:
    log_file = log_dir / "eco_loop.log"
    return log_file.read_text(encoding="utf-8").splitlines()


def test_setup_logging_creates_log_dir_and_file(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    settings = LoggingSettings(log_dir=log_dir, format=LogFormat.CONSOLE)

    setup_logging(settings)
    logging.getLogger("eco_loop.test").info("hello from test")

    assert log_dir.is_dir()
    lines = _read_log_lines(log_dir)
    assert any("hello from test" in line for line in lines)
    assert is_configured() is True


def test_console_format_is_human_readable(tmp_path: Path) -> None:
    settings = LoggingSettings(log_dir=tmp_path / "logs", format=LogFormat.CONSOLE)

    setup_logging(settings)
    logging.getLogger("eco_loop.test").warning("something happened")

    lines = _read_log_lines(tmp_path / "logs")
    last_line = lines[-1]
    assert "WARNING" in last_line
    assert "something happened" in last_line
    # Not JSON.
    assert not last_line.strip().startswith("{")


def test_json_format_emits_parseable_structured_records(tmp_path: Path) -> None:
    settings = LoggingSettings(log_dir=tmp_path / "logs", format=LogFormat.JSON)

    setup_logging(settings)
    logging.getLogger("eco_loop.test").info(
        "zone reading", extra={"zone_name": "Zone1", "temp_c": 22.5}
    )

    lines = _read_log_lines(tmp_path / "logs")
    record = json.loads(lines[-1])

    assert record["message"] == "zone reading"
    assert record["level"] == "INFO"
    assert record["logger"] == "eco_loop.test"
    assert record["zone_name"] == "Zone1"
    assert record["temp_c"] == 22.5
    assert "timestamp" in record


def test_json_format_includes_exception_traceback(tmp_path: Path) -> None:
    settings = LoggingSettings(log_dir=tmp_path / "logs", format=LogFormat.JSON)

    setup_logging(settings)
    logger = logging.getLogger("eco_loop.test")
    try:
        raise ValueError("simulated actuator write failure")
    except ValueError:
        logger.exception("failed to apply setpoint")

    lines = _read_log_lines(tmp_path / "logs")
    record = json.loads(lines[-1])

    assert record["message"] == "failed to apply setpoint"
    assert "ValueError: simulated actuator write failure" in record["exception"]


def test_setup_logging_is_idempotent_and_does_not_duplicate_handlers(tmp_path: Path) -> None:
    settings = LoggingSettings(log_dir=tmp_path / "logs", format=LogFormat.CONSOLE)

    setup_logging(settings)
    setup_logging(settings)
    setup_logging(settings)

    root_logger = logging.getLogger()
    assert len(root_logger.handlers) == 2  # console + rotating file


def test_setup_logging_raises_oserror_when_log_dir_cannot_be_created(tmp_path: Path) -> None:
    blocked_path = tmp_path / "blocked"
    blocked_path.write_text("this is a file, not a directory", encoding="utf-8")
    settings = LoggingSettings(log_dir=blocked_path)

    with pytest.raises(OSError, match="Could not create log directory"):
        setup_logging(settings)


def test_setup_logging_respects_configured_level(tmp_path: Path) -> None:
    settings = LoggingSettings(log_dir=tmp_path / "logs", level="ERROR", format=LogFormat.CONSOLE)

    setup_logging(settings)
    logger = logging.getLogger("eco_loop.test")
    logger.info("should be suppressed")
    logger.error("should appear")

    lines = _read_log_lines(tmp_path / "logs")
    joined = "\n".join(lines)
    assert "should be suppressed" not in joined
    assert "should appear" in joined
