from psycopg import Connection

from yyc_transit.models import Stop


def find_stops(
    conn: Connection,
    *,
    lat: float | None = None,
    lon: float | None = None,
    name: str | None = None,
    radius_m: int = 500,
    limit: int = 10,
) -> list[Stop]:
    """Stops near (lat, lon) within radius_m, or matching a name. Closest first."""
    raise NotImplementedError("Week 2: build with a failing test first")
