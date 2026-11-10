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
            # log.exception() must print the traceback, not just "exc_info": true.
            structlog.processors.format_exc_info,
            # Railway displays the "message" field of JSON log lines.
            structlog.processors.EventRenamer("message"),
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    )
