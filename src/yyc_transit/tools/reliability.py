from typing import Literal

from psycopg import Connection

from yyc_transit.models import Reliability

Window = Literal["am_peak", "midday", "pm_peak", "evening", "all_day"]

# Common transit convention: "on time" = no more than 1 min early and 5 min late.
# Decide your own threshold, document it in the README, and keep it consistent.
ON_TIME_EARLY_SEC = 60
ON_TIME_LATE_SEC = 300


def route_reliability(
    conn: Connection, *, route: str, window: Window = "all_day", days: int = 21
) -> Reliability:
    """On-time performance for a route from archived delay history."""
    raise NotImplementedError("Week 2: needs delay history from the poller")


def compare_routes(
    conn: Connection, *, route_a: str, route_b: str, window: Window = "all_day", days: int = 21
) -> list[Reliability]:
    """Reliability for two routes side by side."""
    return [
        route_reliability(conn, route=route_a, window=window, days=days),
        route_reliability(conn, route=route_b, window=window, days=days),
    ]
