"""Helpers for tool tests: put live/history rows in place without running the poller."""

from datetime import date, datetime

import psycopg
from psycopg import sql

from yyc_transit.gtfs_time import CALGARY_TZ

# Tuesday 2026-11-10 07:41 local: WKDY service runs; T3_AM (07:30 S1, 07:42 S2) is mid-trip.
NOW = datetime(2026, 11, 10, 7, 41, tzinfo=CALGARY_TZ)
TUE = date(2026, 11, 10)

RT_TABLES = ("rt_feed_status", "rt_vehicles", "rt_trips", "rt_stop_predictions", "rt_alerts")


def clear_live(conn: psycopg.Connection) -> None:
    for table in (*RT_TABLES, "stop_delays"):
        conn.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(table)))


def local(hour: int, minute: int, day: date = TUE) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CALGARY_TZ)


def feed_status(conn: psycopg.Connection, feed: str, header_ts: datetime) -> None:
    conn.execute(
        "INSERT INTO rt_feed_status (feed, header_ts, fetched_at, entity_count, is_stale)"
        " VALUES (%s, %s, %s, 1, false)"
        " ON CONFLICT (feed) DO UPDATE SET header_ts = EXCLUDED.header_ts",
        (feed, header_ts, header_ts),
    )


def prediction(
    conn: psycopg.Connection,
    trip_id: str,
    stop_sequence: int,
    stop_id: str,
    route_id: str,
    predicted_at: datetime,
    delay_s: int,
    service_date: date = TUE,
) -> None:
    conn.execute(
        "INSERT INTO rt_stop_predictions VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (trip_id, stop_sequence, stop_id, route_id, service_date, predicted_at, delay_s),
    )


def rt_trip(
    conn: psycopg.Connection, trip_id: str, relationship: str, service_date: date | None = TUE
) -> None:
    conn.execute(
        "INSERT INTO rt_trips (trip_id, route_id, service_date, relationship)"
        " SELECT trip_id, route_id, %s, %s FROM trips WHERE trip_id = %s",
        (service_date, relationship, trip_id),
    )
