from datetime import UTC, datetime

from google.transit import gtfs_realtime_pb2

from yyc_transit.realtime.feeds import is_stale, parse_feed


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
