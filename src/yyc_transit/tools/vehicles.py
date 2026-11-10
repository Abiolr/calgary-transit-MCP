from datetime import datetime

from psycopg import Connection

from yyc_transit.db import queries
from yyc_transit.models import Vehicle, VehiclesResult
from yyc_transit.tools.meta import live_meta, local, minutes
from yyc_transit.tools.routes import resolve_route

MAX_VEHICLES = 20


def vehicles_on_route(conn: Connection, *, route: str, now: datetime) -> VehiclesResult:
    """Latest known position of each vehicle currently serving a route."""
    ref = resolve_route(conn, route)
    rows = conn.execute(
        queries.VEHICLES_ON_ROUTE, {"route_id": ref.route_id, "now": now, "limit": MAX_VEHICLES}
    ).fetchall()
    vehicles = [
        Vehicle(
            vehicle_id=vehicle_id,
            route=ref.short_name,
            headsign=headsign,
            lat=round(lat, 5),
            lon=round(lon, 5),
            delay_min=minutes(delay_s),
            updated_at=local(observed_at),
        )
        for vehicle_id, headsign, lat, lon, observed_at, delay_s, _ in rows
    ]
    return VehiclesResult(
        route=ref.short_name,
        total=rows[0][6] if rows else 0,
        vehicles=vehicles,
        meta=live_meta(conn, "vehicle_positions", now),
    )
