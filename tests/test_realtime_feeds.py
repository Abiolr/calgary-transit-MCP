from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from yyc_transit.realtime.feeds import RETRY_DELAY_S, fetch_feed, is_stale, parse_feed


def _feed_bytes(timestamp: int) -> bytes:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = timestamp
    return feed.SerializeToString()


def test_fresh_feed_is_not_stale() -> None:
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    feed = parse_feed(_feed_bytes(int(now.timestamp()) - 30))
    assert not is_stale(feed, now, max_age_seconds=120)


def test_old_feed_is_stale() -> None:
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    feed = parse_feed(_feed_bytes(int(now.timestamp()) - 600))
    assert is_stale(feed, now, max_age_seconds=120)


def test_missing_timestamp_is_stale() -> None:
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    feed = parse_feed(_feed_bytes(0))
    assert is_stale(feed, now, max_age_seconds=120)


# --- Download with one retry on a damaged file -------------------------------------------

GOOD = (Path(__file__).parent / "fixtures" / "rt" / "trip_updates.pb").read_bytes()
DAMAGED = GOOD[: len(GOOD) // 2]  # what the portal serves for a few seconds at a time


def _client(*bodies: bytes | Exception) -> tuple[httpx.Client, list[str]]:
    """A client whose successive GETs return `bodies` in order."""
    queue = list(bodies)
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        body = queue.pop(0)
        if isinstance(body, Exception):
            raise body
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), requested


def test_damaged_file_is_downloaded_once_more() -> None:
    # About 1 in 3 trip-update downloads were damaged (Nov 2026); a copy a few seconds later
    # is fine. One retry, after a short wait.
    client, requested = _client(DAMAGED, GOOD)
    waits: list[float] = []
    feed = fetch_feed("https://example.test/tu.pb", client, sleep=waits.append)
    assert len(feed.entity) > 0
    assert len(requested) == 2
    assert waits == [RETRY_DELAY_S]


def test_damaged_twice_raises() -> None:
    client, requested = _client(DAMAGED, DAMAGED)
    with pytest.raises(DecodeError):
        fetch_feed("https://example.test/tu.pb", client, sleep=lambda _: None)
    assert len(requested) == 2  # one retry, not a loop


def test_good_file_needs_no_retry() -> None:
    client, requested = _client(GOOD)
    waits: list[float] = []
    fetch_feed("https://example.test/tu.pb", client, sleep=waits.append)
    assert len(requested) == 1
    assert waits == []


def test_network_errors_are_not_retried() -> None:
    # Only damaged files are retried; a timeout would just make the poll slower.
    client, requested = _client(httpx.ConnectTimeout("handshake timed out"))
    with pytest.raises(httpx.ConnectTimeout):
        fetch_feed("https://example.test/tu.pb", client, sleep=lambda _: None)
    assert len(requested) == 1
