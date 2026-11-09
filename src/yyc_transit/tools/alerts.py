from psycopg import Connection

from yyc_transit.models import Alert, Vehicle


def route_alerts(
    conn: Connection, *, route: str | None = None, stop_id: str | None = None
) -> list[Alert]:
    """Active service alerts affecting a route and/or stop."""
    raise NotImplementedError("Week 2")


def vehicles_on_route(conn: Connection, *, route: str) -> list[Vehicle]:
    """Latest known position of each vehicle currently serving a route."""
    raise NotImplementedError("Week 2")
