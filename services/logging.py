"""Logging configuration helpers for the application."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler


def setup_logging() -> None:
    """Purpose: Configure console and file logging without duplicating handlers."""

    os.makedirs("logs", exist_ok=True)

    log_format = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(fmt=log_format, datefmt=date_format)

    root_logger = logging.getLogger()
    root_logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())

    console_handler = logging.StreamHandler()
    console_handler.setLevel(os.getenv("LOG_LEVEL_CONSOLE", "INFO").upper())
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        filename="logs/app.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(os.getenv("LOG_LEVEL_FILE", "INFO").upper())
    file_handler.setFormatter(formatter)

    has_file_handler = any(isinstance(handler, RotatingFileHandler) for handler in root_logger.handlers)
    has_console_handler = any(type(handler) is logging.StreamHandler for handler in root_logger.handlers)

    if not has_file_handler:
        root_logger.addHandler(file_handler)
    if not has_console_handler:
        root_logger.addHandler(console_handler)

    logging.getLogger("httpx").setLevel("WARNING")
    logging.getLogger("googleapiclient").setLevel("WARNING")
