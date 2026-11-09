"""Fetch and parse GTFS-Realtime protobuf feeds."""

from datetime import UTC, datetime

import httpx
from google.transit import gtfs_realtime_pb2


def fetch_feed(url: str, client: httpx.Client) -> gtfs_realtime_pb2.FeedMessage:
    """Download one GTFS-RT feed and parse it into a FeedMessage."""
    response = client.get(url, timeout=15)
    response.raise_for_status()
    return parse_feed(response.content)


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
