from datetime import datetime

from psycopg import Connection

from yyc_transit.models import Arrival


def next_arrivals(
    conn: Connection,
    *,
    stop_id: str,
    route: str | None = None,
    now: datetime,
    limit: int = 5,
) -> list[Arrival]:
    """Next arrivals at a stop: scheduled times from static GTFS, adjusted by live delays.

    `now` is injected so tests are deterministic.
    """
    raise NotImplementedError("Week 2")
