from datetime import datetime, timedelta

from psycopg import Connection

from yyc_transit.db import queries
from yyc_transit.gtfs_time import CALGARY_TZ, service_time_to_datetime
from yyc_transit.models import Arrival, ArrivalsResult
from yyc_transit.service_days import active_service_ids
from yyc_transit.tools.meta import live_meta, local, minutes
from yyc_transit.tools.routes import resolve_route, resolve_stop, route_label

MAX_LIMIT = 20
# A bus scheduled a moment ago may still be at the stop; look this far back.
LOOKBACK = timedelta(minutes=2)
HORIZON = timedelta(hours=3)


def next_arrivals(
    conn: Connection,
    *,
    stop_id: str,
    route: str | None = None,
    now: datetime,
    limit: int = 5,
) -> ArrivalsResult:
    """Next arrivals at a stop: scheduled times from static GTFS, adjusted by live delays.

    `now` is injected so tests are deterministic. If the trip-updates feed is stale, live
    predictions are dropped and the schedule is returned with meta.is_stale = True.
    """
    stop, stop_name = resolve_stop(conn, stop_id)
    route_id = resolve_route(conn, route).route_id if route else None
    meta = live_meta(conn, "trip_updates", now)

    today = now.astimezone(CALGARY_TZ).date()
    yesterday = today - timedelta(days=1)
    rows = conn.execute(
        queries.NEXT_ARRIVALS,
        {
            "stop_id": stop,
            "route_id": route_id,
            "day1": yesterday,
            "day1_start": service_time_to_datetime(yesterday, 0),
            "services1": sorted(active_service_ids(conn, yesterday)),
            "day2": today,
            "day2_start": service_time_to_datetime(today, 0),
            "services2": sorted(active_service_ids(conn, today)),
            "use_live": not meta.is_stale,
            "window_start": now - LOOKBACK,
            "window_end": now + HORIZON,
            "limit": max(1, min(limit, MAX_LIMIT)),
        },
    ).fetchall()

    arrivals = []
    for (
        short_name,
        long_name,
        route_type,
        headsign,
        scheduled_at,
        predicted_at,
        delay_s,
        relationship,
    ) in rows:
        if relationship == "CANCELED":
            status = "cancelled"
        elif predicted_at is not None:
            status = "live"
        else:
            status = "scheduled"
        arrivals.append(
            Arrival(
                route=route_label(short_name, long_name, route_type),
                headsign=headsign,
                scheduled=local(scheduled_at),
                predicted=local(predicted_at) if predicted_at and status == "live" else None,
                delay_min=minutes(delay_s) if status == "live" else None,
                status=status,
            )
        )
    return ArrivalsResult(stop_id=stop, stop_name=stop_name, arrivals=arrivals, meta=meta)
