from datetime import datetime
from typing import Literal

from psycopg import Connection

from yyc_transit.db import queries
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.models import ComparisonResult, Meta, Reliability, ReliabilityResult
from yyc_transit.tools.meta import local, minutes
from yyc_transit.tools.routes import resolve_route

Window = Literal["am_peak", "midday", "pm_peak", "evening", "all_day"]

# Local scheduled hour ranges [from, to).
WINDOW_HOURS: dict[str, tuple[int, int]] = {
    "am_peak": (6, 9),
    "midday": (9, 15),
    "pm_peak": (15, 18),
    "evening": (18, 24),
    "all_day": (0, 24),
}

# Common transit convention: "on time" = no more than 1 min early and 5 min late.
ON_TIME_EARLY_SEC = 60
ON_TIME_LATE_SEC = 300

# Below this the numbers swing too much to mean anything; the model is told so.
MIN_OBSERVATIONS = 200
MIN_DAYS = 3
MAX_DAYS = 90


def _reliability(
    conn: Connection, route: str, window: Window, days: int, now: datetime
) -> tuple[Reliability, datetime | None]:
    ref = resolve_route(conn, route)
    days = max(1, min(days, MAX_DAYS))
    hour_from, hour_to = WINDOW_HOURS[window]
    row = conn.execute(
        queries.ROUTE_RELIABILITY,
        {
            "route_id": ref.route_id,
            "today": now.astimezone(CALGARY_TZ).date(),
            "days": days,
            "hour_from": hour_from,
            "hour_to": hour_to,
            "early_s": ON_TIME_EARLY_SEC,
            "late_s": ON_TIME_LATE_SEC,
        },
    ).fetchone()
    assert row is not None  # aggregate query always returns a row
    observations, days_of_data, on_time, median_s, p90_s, latest = row
    reliability = Reliability(
        route=ref.short_name,
        window=window,
        days_requested=days,
        days_of_data=days_of_data,
        observations=observations,
        on_time_pct=round(float(on_time) * 100, 1) if on_time is not None else None,
        median_delay_min=minutes(median_s),
        p90_delay_min=minutes(p90_s),
        enough_data=observations >= MIN_OBSERVATIONS and days_of_data >= MIN_DAYS,
    )
    return reliability, latest


def route_reliability(
    conn: Connection,
    *,
    route: str,
    window: Window = "all_day",
    days: int = 21,
    now: datetime,
) -> ReliabilityResult:
    """On-time performance for a route from archived delay history."""
    reliability, latest = _reliability(conn, route, window, days, now)
    meta = Meta(data_as_of=local(latest) if latest else None, is_stale=False)
    return ReliabilityResult(**reliability.model_dump(), meta=meta)


def compare_routes(
    conn: Connection,
    *,
    route_a: str,
    route_b: str,
    window: Window = "all_day",
    days: int = 21,
    now: datetime,
) -> ComparisonResult:
    """Reliability for two routes side by side."""
    results = [_reliability(conn, r, window, days, now) for r in (route_a, route_b)]
    latest = max((t for _, t in results if t is not None), default=None)
    return ComparisonResult(
        routes=[r for r, _ in results],
        meta=Meta(data_as_of=local(latest) if latest else None, is_stale=False),
    )
