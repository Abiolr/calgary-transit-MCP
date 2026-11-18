"""Fetch and parse GTFS-Realtime protobuf feeds."""

import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import structlog
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

log = structlog.get_logger()

# The City's portal often serves a damaged .pb (about 1 in 3 trip-update downloads in
# Nov 2026); a copy downloaded a few seconds later is fine. So a damaged file gets exactly
# one more try. Network errors aren't retried: they'd only make the poll slower.
RETRY_DELAY_S = 5.0


def fetch_feed(
    url: str, client: httpx.Client, *, sleep: Callable[[float], None] = time.sleep
) -> gtfs_realtime_pb2.FeedMessage:
    """Download one GTFS-RT feed and parse it, retrying once if the file is damaged."""
    response = _download(url, client)
    try:
        return parse_feed(response.content)
    except DecodeError:
        # Sizes tell a truncated download (received < announced) from a bad file.
        log.info(
            "rt_feed.damaged_retry",
            url=url,
            received_bytes=len(response.content),
            announced_bytes=response.headers.get("content-length"),
            content_encoding=response.headers.get("content-encoding"),
            head=response.content[:16].hex(),
        )
    sleep(RETRY_DELAY_S)
    return parse_feed(_download(url, client).content)


def _download(url: str, client: httpx.Client) -> httpx.Response:
    response = client.get(url, timeout=15)
    response.raise_for_status()
    return response


def parse_feed(payload: bytes) -> gtfs_realtime_pb2.FeedMessage:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(payload)
    return feed


def feed_timestamp(feed: gtfs_realtime_pb2.FeedMessage) -> datetime | None:
    """When the producer generated this feed. None if missing."""
    ts = feed.header.timestamp
    return datetime.fromtimestamp(ts, tz=UTC) if ts else None


def is_stale(feed: gtfs_realtime_pb2.FeedMessage, now: datetime, max_age_seconds: int) -> bool:
    ts = feed_timestamp(feed)
    return ts is None or (now - ts).total_seconds() > max_age_seconds
