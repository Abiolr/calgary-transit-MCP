"""Which GTFS services run on a given service date."""

from datetime import date

from psycopg import Connection

from yyc_transit.db import queries


def active_service_ids(conn: Connection, day: date) -> set[str]:
    """Service ids running on `day`: calendar.txt rules plus calendar_dates.txt exceptions.

    `day` is a service date (the date the trip's schedule belongs to), not a wall-clock
    date: a 25:15:00 trip on Tuesday's service runs at 01:15 on Wednesday.
    """
    rows = conn.execute(queries.ACTIVE_SERVICE_IDS, {"day": day}).fetchall()
    return {r[0] for r in rows}
