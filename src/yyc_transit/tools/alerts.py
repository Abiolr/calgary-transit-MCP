from datetime import datetime

from psycopg import Connection

from yyc_transit.db import queries
from yyc_transit.models import Alert, AlertsResult
from yyc_transit.tools.meta import live_meta, local
from yyc_transit.tools.routes import resolve_route, resolve_stop, route_label

MAX_ALERTS = 10
MAX_DESCRIPTION_CHARS = 500


def _truncate(text: str | None) -> str | None:
    if text is None or len(text) <= MAX_DESCRIPTION_CHARS:
        return text
    return text[: MAX_DESCRIPTION_CHARS - 1].rstrip() + "…"


def route_alerts(
    conn: Connection,
    *,
    route: str | None = None,
    stop_id: str | None = None,
    now: datetime,
) -> AlertsResult:
    """Active service alerts affecting a route and/or stop (all active alerts if neither)."""
    route_id = resolve_route(conn, route).route_id if route else None
    stop = resolve_stop(conn, stop_id)[0] if stop_id else None
    rows = conn.execute(
        queries.ACTIVE_ALERTS,
        {"now": now, "route_id": route_id, "stop_id": stop, "limit": MAX_ALERTS},
    ).fetchall()
    alerts = [
        Alert(
            header=header,
            effect=effect,
            description=_truncate(description),
            routes=[route_label(short, long, int(kind)) for short, long, kind in routes],
            active_until=local(active_end) if active_end else None,
        )
        for header, effect, description, active_end, routes in rows
    ]
    return AlertsResult(alerts=alerts, meta=live_meta(conn, "alerts", now))
