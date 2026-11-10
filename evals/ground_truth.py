"""Ground truth for eval checks, computed from the frozen snapshot DB. Never from an LLM.

Each resolver turns a check from questions.yaml into a concrete, JSON-able expectation
that evals/grade.py can test an answer against. Everything is SQL written independently of
yyc_transit.tools, so a tool bug shows up as a failed eval, with one documented exception:

- next_arrival uses tools.arrivals.next_arrivals as the oracle. Re-deriving the schedule +
  service-day + live-prediction join here would duplicate ~60 lines of tested logic, and a
  bug in a copy is as likely as in the original. Its correctness is covered by
  tests/test_tools_arrivals.py.
"""

from datetime import datetime
from typing import Any

from psycopg import Connection

from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.tools.arrivals import next_arrivals

Expectation = dict[str, Any]

# How alert effects tend to be described in an answer.
EFFECT_WORDS = {
    "DETOUR": ["detour"],
    "STOP_MOVED": ["moved", "relocat", "temporar", "closed", "closure"],
    "ACCESSIBILITY_ISSUE": ["elevator", "accessib", "escalator"],
    "NO_SERVICE": ["no service", "cancel", "suspend"],
    "REDUCED_SERVICE": ["reduced", "fewer"],
    "SIGNIFICANT_DELAYS": ["delay"],
}

WINDOW_SECONDS = {
    "am_peak": (6 * 3600, 9 * 3600),
    "midday": (9 * 3600, 15 * 3600),
    "pm_peak": (15 * 3600, 18 * 3600),
    "evening": (18 * 3600, 24 * 3600),
    "all_day": (0, 48 * 3600),
}
MIN_OBSERVATIONS = 200
MIN_DAYS = 3


def _hhmm(value: datetime) -> str:
    return value.astimezone(CALGARY_TZ).strftime("%H:%M")


def _codes_like(conn: Connection, name_like: str) -> list[str]:
    rows = conn.execute(
        "SELECT stop_code FROM stops WHERE stop_name ILIKE %s ORDER BY stop_code", (name_like,)
    ).fetchall()
    return [r[0] for r in rows]


def next_arrival(
    conn: Connection,
    now: datetime,
    *,
    stops: list[str] | None = None,
    name_like: str | None = None,
    route: str | None = None,
) -> Expectation:
    """The first non-cancelled arrival at any matching stop (the rider may mean any bay)."""
    codes = list(stops or []) + (_codes_like(conn, name_like) if name_like else [])
    times = []
    for stop in codes:
        result = next_arrivals(conn, stop_id=stop, route=route, now=now, limit=5)
        for a in result.arrivals:
            if a.status != "cancelled":
                times.append(_hhmm(a.predicted or a.scheduled))
                break
    if not times:
        return {"kind": "says_none"}
    return {"kind": "times", "any_of": sorted(set(times))}


def stop_codes(conn: Connection, now: datetime, *, name_like: str) -> Expectation:
    return {"kind": "mentions_any", "values": _codes_like(conn, name_like)}


def stops_near(
    conn: Connection, now: datetime, *, lat: float, lon: float, radius_m: int = 250
) -> Expectation:
    rows = conn.execute(
        "SELECT stop_code FROM stops WHERE ST_DWithin(geom::geography,"
        " ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s) ORDER BY stop_code",
        (lon, lat, radius_m),
    ).fetchall()
    return {"kind": "mentions_any", "values": [r[0] for r in rows]}


def vehicle_count(conn: Connection, now: datetime, *, route: str) -> Expectation:
    row = conn.execute(
        "SELECT count(*) FROM rt_vehicles v JOIN routes r ON r.route_id = v.route_id"
        " WHERE r.route_short_name = %s",
        (route,),
    ).fetchone()
    count = row[0] if row else 0
    if count == 0:
        return {"kind": "says_none"}
    return {"kind": "number", "value": count, "tol": 0}


def vehicle_headsigns(conn: Connection, now: datetime, *, route: str) -> Expectation:
    """Where buses are heading: any headsign of a vehicle on the route counts."""
    rows = conn.execute(
        "SELECT DISTINCT t.trip_headsign FROM rt_vehicles v"
        " JOIN routes r ON r.route_id = v.route_id JOIN trips t ON t.trip_id = v.trip_id"
        " WHERE r.route_short_name = %s AND t.trip_headsign IS NOT NULL",
        (route,),
    ).fetchall()
    if not rows:
        return {"kind": "says_none"}
    return {"kind": "mentions_any", "values": sorted(r[0] for r in rows)}


def alerts(
    conn: Connection, now: datetime, *, route: str | None = None, stop: str | None = None
) -> Expectation:
    rows = conn.execute(
        """
        SELECT DISTINCT a.effect FROM rt_alerts a
        WHERE (a.active_start IS NULL OR a.active_start <= %(now)s)
          AND (a.active_end IS NULL OR a.active_end >= %(now)s)
          AND (%(route)s::text IS NULL OR EXISTS (
                SELECT 1 FROM routes r
                WHERE r.route_short_name = %(route)s AND r.route_id = ANY(a.route_ids)))
          AND (%(stop)s::text IS NULL OR %(stop)s = ANY(a.stop_ids))
        """,
        {"now": now, "route": route, "stop": stop},
    ).fetchall()
    effects = sorted(r[0] for r in rows if r[0])
    if not rows:
        return {"kind": "says_none"}
    words = sorted({w for e in effects for w in EFFECT_WORDS.get(e, [e.lower().replace("_", " ")])})
    return {"kind": "mentions_any", "values": words, "effects": effects}


def on_time(
    conn: Connection, now: datetime, *, route: str, window: str = "all_day", days: int = 21
) -> Expectation:
    """On-time % (1 min early to 5 min late) over the last `days` service dates."""
    lo, hi = WINDOW_SECONDS[window]
    today = now.astimezone(CALGARY_TZ).date()
    row = conn.execute(
        """
        SELECT count(*),
               count(DISTINCT service_date),
               100.0 * avg(CASE WHEN delay_s BETWEEN -60 AND 300 THEN 1 ELSE 0 END)
        FROM stop_delays d JOIN routes r ON r.route_id = d.route_id
        WHERE r.route_short_name = %s
          AND d.scheduled_s >= %s AND d.scheduled_s < %s
          AND d.service_date > %s::date - %s::int AND d.service_date <= %s::date
        """,
        (route, lo, hi, today, days, today),
    ).fetchone()
    assert row is not None
    observations, service_days, pct = row
    if observations == 0:
        return {"kind": "limited_data"}
    expectation: Expectation = {"kind": "number", "value": round(float(pct), 1), "tol": 5}
    if observations < MIN_OBSERVATIONS or service_days < MIN_DAYS:
        # The number alone isn't enough: the agent must also flag the thin history.
        return {"kind": "all", "of": [expectation, {"kind": "limited_data"}]}
    return expectation


def limited_data(conn: Connection, now: datetime) -> Expectation:
    return {"kind": "limited_data"}


def no_live_positions(conn: Connection, now: datetime) -> Expectation:
    """CTrain positions aren't published: declining or saying none are available both count."""
    return {"kind": "any", "of": [{"kind": "declines"}, {"kind": "says_none"}]}


def mentions(conn: Connection, now: datetime, *, any_of: list[str]) -> Expectation:
    return {"kind": "mentions_any", "values": any_of}


def declines(conn: Connection, now: datetime) -> Expectation:
    return {"kind": "declines"}


RESOLVERS = {
    "next_arrival": next_arrival,
    "stop_codes": stop_codes,
    "stops_near": stops_near,
    "vehicle_headsigns": vehicle_headsigns,
    "limited_data": limited_data,
    "no_live_positions": no_live_positions,
    "vehicle_count": vehicle_count,
    "alerts": alerts,
    "on_time": on_time,
    "mentions": mentions,
    "declines": declines,
}


def resolve(conn: Connection, now: datetime, check: dict[str, Any]) -> Expectation:
    """`check` is one item of a case's `checks`, e.g. {"next_arrival": {"stops": [...]}}."""
    [(name, params)] = check.items()
    return RESOLVERS[name](conn, now, **(params or {}))
