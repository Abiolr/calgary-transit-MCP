"""MCP server. Thin wrappers only: real logic lives in yyc_transit.tools.

Tool docstrings are what the LLM reads to decide which tool to call.
Treat them as product copy: precise, short, and tuned against the eval suite.
"""

import argparse
from datetime import datetime

from mcp.server.mcpserver import MCPServer  # MCP Python SDK v2 (was FastMCP in v1)
from mcp.types import ToolAnnotations

from yyc_transit import ATTRIBUTION
from yyc_transit.db.pool import get_pool
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.log import configure_logging
from yyc_transit.models import Alert, Arrival, Reliability, Stop, Vehicle
from yyc_transit.tools import alerts, arrivals, reliability, stops
from yyc_transit.tools.reliability import Window

mcp = MCPServer(
    "yyc-transit",
    instructions=(
        "Calgary Transit schedules, live arrivals, alerts and historical reliability. "
        f"{ATTRIBUTION}"
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@mcp.tool(annotations=READ_ONLY)
def find_stops(
    lat: float | None = None,
    lon: float | None = None,
    name: str | None = None,
    radius_m: int = 500,
    limit: int = 10,
) -> list[Stop]:
    """Find Calgary Transit bus stops and CTrain platforms near a coordinate or by name.

    Use this first to get a stop_id when the user mentions a place, address or stop name.
    """
    with get_pool().connection() as conn:
        return stops.find_stops(conn, lat=lat, lon=lon, name=name, radius_m=radius_m, limit=limit)


@mcp.tool(annotations=READ_ONLY)
def next_arrivals(stop_id: str, route: str | None = None, limit: int = 5) -> list[Arrival]:
    """Upcoming arrivals at a stop, including live delays when available.

    Requires a stop_id from find_stops. Optionally filter by route number (e.g. "3").
    """
    with get_pool().connection() as conn:
        return arrivals.next_arrivals(
            conn, stop_id=stop_id, route=route, now=datetime.now(CALGARY_TZ), limit=limit
        )


@mcp.tool(annotations=READ_ONLY)
def route_alerts(route: str | None = None, stop_id: str | None = None) -> list[Alert]:
    """Active Calgary Transit service alerts (detours, cancellations) for a route or stop."""
    with get_pool().connection() as conn:
        return alerts.route_alerts(conn, route=route, stop_id=stop_id)


@mcp.tool(annotations=READ_ONLY)
def vehicles_on_route(route: str) -> list[Vehicle]:
    """Live positions of buses or trains currently running on a route."""
    with get_pool().connection() as conn:
        return alerts.vehicles_on_route(conn, route=route)


@mcp.tool(annotations=READ_ONLY)
def route_reliability(route: str, window: Window = "all_day", days: int = 21) -> Reliability:
    """Historical on-time performance for a route, from recorded live data.

    Use for questions like "is the 3 usually late in the morning?".
    window: am_peak (6-9), midday (9-15), pm_peak (15-18), evening (18+), all_day.
    """
    with get_pool().connection() as conn:
        return reliability.route_reliability(conn, route=route, window=window, days=days)


@mcp.tool(annotations=READ_ONLY)
def compare_routes(
    route_a: str, route_b: str, window: Window = "all_day", days: int = 21
) -> list[Reliability]:
    """Compare historical on-time performance of two routes side by side."""
    with get_pool().connection() as conn:
        return reliability.compare_routes(
            conn, route_a=route_a, route_b=route_b, window=window, days=days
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
