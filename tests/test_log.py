"""Log output format (pure, no DB)."""

import json
from collections.abc import Iterator

import pytest
import structlog

from yyc_transit.log import configure_logging


@pytest.fixture(autouse=True)
def _reset_structlog() -> Iterator[None]:
    # configure_logging binds pytest's captured stderr; don't leak it into later tests.
    yield
    structlog.reset_defaults()


def _last_line(capsys: pytest.CaptureFixture[str]) -> dict:
    return json.loads(capsys.readouterr().err.strip().splitlines()[-1])


def test_logs_use_message_key(capsys: pytest.CaptureFixture[str]) -> None:
    # Railway shows the "message" field of JSON logs; with "event" its log lines were blank.
    configure_logging()
    structlog.get_logger().info("rt_poll.done", vehicles=3)
    line = _last_line(capsys)
    assert line["message"] == "rt_poll.done"
    assert line["level"] == "info"
    assert line["vehicles"] == 3


def test_exceptions_include_the_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    # log.exception used to print only "exc_info": true, hiding the actual error.
    configure_logging()
    try:
        raise RuntimeError("duplicate key")
    except RuntimeError:
        structlog.get_logger().exception("rt_poll.failed")
    line = _last_line(capsys)
    assert "RuntimeError: duplicate key" in line["exception"]
    assert "exc_info" not in line
