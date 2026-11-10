"""Structured logging setup."""

import logging
import sys

import structlog


def configure_logging(level: str = "INFO") -> None:
    # Log to stderr: with the stdio transport, stdout carries MCP protocol messages.
    logging.basicConfig(stream=sys.stderr, level=level, format="%(message)s")
    # Every 30 s poll would otherwise log 6 HTTP lines and 2 scheduler lines.
    for noisy in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    )
