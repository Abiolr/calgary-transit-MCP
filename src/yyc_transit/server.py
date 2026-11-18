"""MCP server. Thin wrappers only: real logic lives in yyc_transit.tools.

Tool docstrings are what the LLM reads to decide which tool to call.
Treat them as product copy: precise, short, and tuned against the eval suite.
ToolError raised in tools/ reaches the model as an error message it can act on.
"""

import argparse
import os
from datetime import datetime
from importlib.metadata import version

from mcp.server.mcpserver import MCPServer  # MCP Python SDK v2 (was FastMCP in v1)
from mcp.types import ToolAnnotations

from yyc_transit import ATTRIBUTION
from yyc_transit.db.pool import get_pool
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.log import configure_logging
from yyc_transit.models import (
    AlertsResult,
    ArrivalsResult,
    ComparisonResult,
    ReliabilityResult,
    StopsResult,
    VehiclesResult,
)
from yyc_transit.tools import alerts, arrivals, reliability, stops, vehicles
from yyc_transit.tools.reliability import Window

mcp = MCPServer(
    "yyc-transit",
    title="Calgary Transit",
    version=version("yyc-transit-mcp"),
    website_url="https://github.com/Abiolr/calgary-transit-MCP",
    instructions=(
        "Calgary Transit schedules, live arrivals, alerts and historical reliability. "
        "Times are Calgary local time. If meta.is_stale is true, tell the user the live "
        f"data may be out of date. {ATTRIBUTION}"
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _now() -> datetime:
    """Current Calgary time, or the frozen instant in YYC_TRANSIT_NOW (evals use a DB snapshot
    and must see the moment it was taken)."""
    frozen = os.environ.get("YYC_TRANSIT_NOW")
    if not frozen:
        return datetime.now(CALGARY_TZ)
    value = datetime.fromisoformat(frozen)
    if value.tzinfo is None:
        raise ValueError("YYC_TRANSIT_NOW must include a timezone offset")
    return value.astimezone(CALGARY_TZ)


@mcp.tool(annotations=READ_ONLY)
def find_stops(
    lat: float | None = None,
    lon: float | None = None,
    name: str | None = None,
    radius_m: int = 500,
    route: str | None = None,
    limit: int = 10,
) -> StopsResult:
    """Find Calgary Transit bus stops and CTrain stations near a coordinate, by name, or by
    the stop number posted at the stop.

    Use this first to get a stop_id when the user mentions a place, intersection or stop.
    name examples: "Centre St and 16 Ave", "City Hall station", "#4585".
    An intersection usually has one stop per direction (NB/SB/EB/WB); each lists its routes.
    If the question names a route ("MAX Orange at Brentwood"), pass it as route: big
    stations have many bays, and this returns only the ones that route serves.
    """
    with get_pool().connection() as conn:
        return stops.find_stops(
            conn, lat=lat, lon=lon, name=name, radius_m=radius_m, route=route, limit=limit
        )


@mcp.tool(annotations=READ_ONLY)
def next_arrivals(stop_id: str, route: str | None = None, limit: int = 5) -> ArrivalsResult:
    """Upcoming arrivals at a stop in the next 3 hours, with live delays when available.

    Requires a stop_id from find_stops (or the posted stop number). Optionally filter by
    route, e.g. "3" or "Red Line". status is live, scheduled (no live data) or cancelled.
    """
    with get_pool().connection() as conn:
        return arrivals.next_arrivals(conn, stop_id=stop_id, route=route, now=_now(), limit=limit)


@mcp.tool(annotations=READ_ONLY)
def route_alerts(route: str | None = None, stop_id: str | None = None) -> AlertsResult:
    """Active Calgary Transit service alerts (detours, closures, delays) for a route or stop.

    With no arguments, returns all active alerts.
    """
    with get_pool().connection() as conn:
        return alerts.route_alerts(conn, route=route, stop_id=stop_id, now=_now())


@mcp.tool(annotations=READ_ONLY)
def vehicles_on_route(route: str) -> VehiclesResult:
    """Live positions of buses or trains currently running on a route, with each one's
    headsign and current delay. route: number or name, e.g. "3", "MAX Teal", "Blue Line".
    """
    with get_pool().connection() as conn:
        return vehicles.vehicles_on_route(conn, route=route, now=_now())


@mcp.tool(annotations=READ_ONLY)
def route_reliability(route: str, window: Window = "all_day", days: int = 21) -> ReliabilityResult:
    """Historical on-time performance for a route, from recorded live data.

    Use for questions like "is the 3 usually late in the morning?".
    window: am_peak (6-9), midday (9-15), pm_peak (15-18), evening (18-24), all_day.
    On time = 1 min early to 5 min late. If enough_data is false, say the history is too short.
    """
    with get_pool().connection() as conn:
        return reliability.route_reliability(
            conn, route=route, window=window, days=days, now=_now()
        )


@mcp.tool(annotations=READ_ONLY)
def compare_routes(
    route_a: str, route_b: str, window: Window = "all_day", days: int = 21
) -> ComparisonResult:
    """Compare historical on-time performance of two routes side by side."""
    with get_pool().connection() as conn:
        return reliability.compare_routes(
            conn, route_a=route_a, route_b=route_b, window=window, days=days, now=_now()
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Calgary Transit MCP server")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    configure_logging()
    if args.transport == "streamable-http":
        # Bind all interfaces inside Docker. In production, put this behind a proxy
        # and configure transport_security allowed hosts.
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
