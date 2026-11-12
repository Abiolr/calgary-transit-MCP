"""One poll cycle: fetch the three RT feeds, update live state, upsert delay history.

Live tables (rt_*) are replaced in one transaction per poll, so readers never see half a
poll. History (stop_delays) keeps ONE row per (service_date, trip_id, stop_sequence),
written only once the vehicle is at or just past the stop and overwritten by later polls
while the stop stays in the feed. We never store every 30-second snapshot.
"""

import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, timedelta

import structlog
from google.transit import gtfs_realtime_pb2 as pb
from psycopg import Connection, sql

from yyc_transit.config import Settings
from yyc_transit.db import queries
from yyc_transit.gtfs_time import CALGARY_TZ, service_time_to_datetime
from yyc_transit.realtime.feeds import feed_timestamp, is_stale
from yyc_transit.realtime.parse import (
    parse_alerts,
    parse_trip_updates,
    parse_vehicle_positions,
    resolve_delay,
)
from yyc_transit.service_days import active_service_ids

log = structlog.get_logger()

Fetch = Callable[[str], pb.FeedMessage]

# A prediction counts as an observation once it is at most this far in the future
# (vehicle arriving now) and no older than HISTORY_LOOKBACK (passed stops linger in the feed).
HISTORY_LOOKAHEAD = timedelta(seconds=60)
HISTORY_LOOKBACK = timedelta(minutes=10)

# Since Alberta's permanent UTC-6 (Nov 2026), CTrain predictions arrive ~1 h late, as if
# the producer still used UTC-7 (checked 2026-11-11: stops due within minutes were predicted
# an hour out). Delays in this window are shifted back an hour, so the fix switches itself
# off once the City corrects the feed. Shifted predictions stay out of the delay history
# until the residual (0-5 min early) is confirmed against real arrivals.
LRT_ROUTE_TYPE = 0
SUSPECT_OFFSET_S = range(55 * 60, 65 * 60 + 1)
HOUR = timedelta(hours=1)


def _replace(
    conn: Connection, table: str, columns: Sequence[str], rows: Iterable[Sequence[object]]
) -> int:
    conn.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(table)))
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    count = 0
    with conn.cursor() as cur, cur.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)
            count += 1
    return count


def _trip_routes(conn: Connection, trip_ids: list[str]) -> dict[str, tuple[str, str, int]]:
    """trip_id -> (route_id, service_id, route_type) for trips in the current static feed."""
    rows = conn.execute(queries.TRIPS_BY_ID, {"trip_ids": trip_ids}).fetchall()
    return {r[0]: (r[1], r[2], r[3]) for r in rows}


def _apply_trip_updates(conn: Connection, feed: pb.FeedMessage, counts: Counter[str]) -> None:
    header = feed_timestamp(feed)
    assert header is not None  # stale (timestamp-less) feeds never get here
    observed = parse_trip_updates(feed)
    trip_ids = [t.trip_id for t in observed]
    static_trips = _trip_routes(conn, trip_ids)
    schedule = {
        (r[0], r[1]): (r[2], r[3])
        for r in conn.execute(queries.STOP_TIMES_FOR_TRIPS, {"trip_ids": trip_ids}).fetchall()
    }
    today = header.astimezone(CALGARY_TZ).date()
    candidate_days = (today - timedelta(days=1), today)
    active = {day: active_service_ids(conn, day) for day in candidate_days}

    unmatched: list[str] = []
    ctrain_samples: list[str] = []
    trip_rows: list[tuple[str, str | None, date | None, str]] = []
    prediction_rows: list[tuple[str, int, str, str, date, datetime, int]] = []
    history_rows: list[tuple[date, str, int, str, str, datetime, datetime, int, int]] = []

    for trip in observed:
        counts["duplicate_conflicts"] += trip.conflicting_stops
        static = static_trips.get(trip.trip_id)
        if static is None:
            unmatched.append(trip.trip_id)
            continue
        route_id, service_id, route_type = static
        days = [d for d in candidate_days if service_id in active[d]]
        trip_service_date: date | None = None
        for p in trip.predictions:
            stop = schedule.get((trip.trip_id, p.stop_sequence))
            if stop is None or stop[1] is None:
                counts["unknown_stops"] += 1
                continue
            stop_id, scheduled_s = stop
            resolved = resolve_delay(p.predicted_at, scheduled_s, days)
            if resolved is None:
                counts["rejected_delays"] += 1
                continue
            hour_shifted = route_type == LRT_ROUTE_TYPE and resolved.delay_s in SUSPECT_OFFSET_S
            if hour_shifted:
                counts["ctrain_hour_offsets"] += 1
                if len(ctrain_samples) < 3:
                    ctrain_samples.append(f"{trip.trip_id}:{p.stop_sequence}:{resolved.delay_s}")
                resolved = resolved._replace(
                    delay_s=resolved.delay_s - int(HOUR.total_seconds()),
                    predicted_at=resolved.predicted_at - HOUR,
                )
            counts["utc_date_fixes"] += resolved.day_shifted
            trip_service_date = trip_service_date or resolved.service_date
            prediction_rows.append(
                (
                    trip.trip_id,
                    p.stop_sequence,
                    stop_id,
                    route_id,
                    resolved.service_date,
                    resolved.predicted_at,
                    resolved.delay_s,
                )
            )
            in_window = (
                header - HISTORY_LOOKBACK <= resolved.predicted_at <= header + HISTORY_LOOKAHEAD
            )
            if in_window and not hour_shifted:
                history_rows.append(
                    (
                        resolved.service_date,
                        trip.trip_id,
                        p.stop_sequence,
                        route_id,
                        stop_id,
                        service_time_to_datetime(resolved.service_date, scheduled_s),
                        resolved.predicted_at,
                        resolved.delay_s,
                        scheduled_s,
                    )
                )
        trip_rows.append((trip.trip_id, route_id, trip_service_date, trip.relationship))

    counts["trips"] = _replace(
        conn, "rt_trips", ("trip_id", "route_id", "service_date", "relationship"), trip_rows
    )
    counts["predictions"] = _replace(
        conn,
        "rt_stop_predictions",
        (
            "trip_id",
            "stop_sequence",
            "stop_id",
            "route_id",
            "service_date",
            "predicted_at",
            "delay_s",
        ),
        prediction_rows,
    )
    if history_rows:
        with conn.cursor() as cur:
            cur.executemany(queries.UPSERT_STOP_DELAY, history_rows)
    counts["history_upserts"] = len(history_rows)
    counts["unmatched_trips"] = len(unmatched)
    if ctrain_samples:
        log.info(
            "rt_poll.ctrain_hour_offset",
            count=counts["ctrain_hour_offsets"],
            sample=ctrain_samples,
        )
    if unmatched:
        # Usually the static feed rolled over and needs re-ingesting.
        log.warning("rt_poll.unmatched_trips", count=len(unmatched), sample=unmatched[:5])


def _apply_vehicles(conn: Connection, feed: pb.FeedMessage, counts: Counter[str]) -> None:
    observed = parse_vehicle_positions(feed)
    trip_ids = [v.trip_id for v in observed if v.trip_id]
    routes = _trip_routes(conn, trip_ids)
    rows = [
        (
            v.vehicle_id,
            v.trip_id,
            routes[v.trip_id][0] if v.trip_id in routes else None,
            v.lat,
            v.lon,
            v.observed_at,
        )
        for v in observed
    ]
    counts["vehicles"] = _replace(
        conn,
        "rt_vehicles",
        ("vehicle_id", "trip_id", "route_id", "lat", "lon", "observed_at"),
        rows,
    )


def _route_id_map(conn: Connection) -> dict[str, str]:
    mapping: dict[str, str] = {}
    rows = conn.execute(queries.ROUTE_ID_SPELLINGS).fetchall()
    # Lowest priority first so exact route_id matches win.
    for column in (2, 1, 0):
        for row in rows:
            if row[column]:
                mapping[row[column]] = row[0]
    return mapping


def _apply_alerts(conn: Connection, feed: pb.FeedMessage, counts: Counter[str]) -> None:
    route_map = _route_id_map(conn)
    rows = [
        (
            a.alert_id,
            a.effect,
            a.header,
            a.description,
            a.active_start,
            a.active_end,
            [route_map.get(r, r) for r in a.route_ids],
            a.stop_ids,
        )
        for a in parse_alerts(feed)
    ]
    counts["alerts"] = _replace(
        conn,
        "rt_alerts",
        (
            "alert_id",
            "effect",
            "header",
            "description",
            "active_start",
            "active_end",
            "route_ids",
            "stop_ids",
        ),
        rows,
    )


_APPLY = {
    "trip_updates": _apply_trip_updates,
    "vehicle_positions": _apply_vehicles,
    "alerts": _apply_alerts,
}


def poll_once(conn: Connection, fetch: Fetch, settings: Settings, now: datetime) -> dict[str, int]:
    """Run one poll cycle. Returns counts for logging.

    `fetch` takes a URL and returns a parsed FeedMessage (injected so tests stay offline).
    """
    started = time.perf_counter()
    counts: Counter[str] = Counter(
        feed_errors=0, stale_feeds=0, unmatched_trips=0, utc_date_fixes=0, ctrain_hour_offsets=0
    )
    urls = {
        "trip_updates": settings.gtfs_rt_trip_updates_url,
        "vehicle_positions": settings.gtfs_rt_vehicle_positions_url,
        "alerts": settings.gtfs_rt_alerts_url,
    }

    fresh: dict[str, pb.FeedMessage] = {}
    statuses: list[dict[str, object]] = []
    for name, url in urls.items():
        status: dict[str, object] = {
            "feed": name,
            "header_ts": None,
            "fetched_at": now,
            "entity_count": None,
            "is_stale": True,
            "error": None,
        }
        try:
            feed = fetch(url)
        except Exception as exc:
            counts["feed_errors"] += 1
            status["error"] = f"{type(exc).__name__}: {exc}"[:500]
            log.warning("rt_poll.feed_error", feed=name, error=status["error"])
            statuses.append(status)
            continue
        stale = is_stale(feed, now, settings.rt_stale_after_seconds)
        status.update(header_ts=feed_timestamp(feed), entity_count=len(feed.entity), is_stale=stale)
        statuses.append(status)
        if stale:
            counts["stale_feeds"] += 1
            log.warning("rt_poll.stale_feed", feed=name, header_ts=str(status["header_ts"]))
        else:
            fresh[name] = feed

    with conn.transaction():
        for status in statuses:
            conn.execute(queries.UPSERT_FEED_STATUS, status)
        for name, feed in fresh.items():
            _APPLY[name](conn, feed, counts)

    counts["duration_ms"] = round((time.perf_counter() - started) * 1000)
    return dict(counts)
