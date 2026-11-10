"""Build the `meta` block every tool returns."""

from datetime import datetime

from psycopg import Connection

from yyc_transit.config import get_settings
from yyc_transit.db import queries
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.models import Meta


def local(value: datetime) -> datetime:
    """Times go out in Calgary local time so the model never has to convert from UTC."""
    return value.astimezone(CALGARY_TZ)


def static_meta(conn: Connection) -> Meta:
    row = conn.execute(queries.STATIC_FEED_LOADED_AT).fetchone()
    loaded_at = row[0] if row else None
    return Meta(data_as_of=local(loaded_at) if loaded_at else None, is_stale=False)


def live_meta(conn: Connection, feed: str, now: datetime) -> Meta:
    """Freshness of one realtime feed, judged NOW from its header timestamp.

    The stored is_stale flag isn't used: if the worker stops, it would claim "fresh" forever.
    """
    row = conn.execute(queries.FEED_HEADER_TS, {"feed": feed}).fetchone()
    header_ts: datetime | None = row[0] if row else None
    if header_ts is None:
        return Meta(data_as_of=None, is_stale=True)
    age = (now - header_ts).total_seconds()
    return Meta(data_as_of=local(header_ts), is_stale=age > get_settings().rt_stale_after_seconds)


def minutes(delay_s: int | float | None) -> float | None:
    return None if delay_s is None else round(delay_s / 60, 1)
