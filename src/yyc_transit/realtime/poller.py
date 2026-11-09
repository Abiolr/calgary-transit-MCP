"""One poll cycle: fetch the three RT feeds, update live state, append delay history.

Week 2. Key design rule: store ONE delay row per (service_date, trip_id, stop_sequence),
upserted as predictions update, finalized once the vehicle has passed the stop.
Do not store every 30-second snapshot.
"""

from psycopg import Connection


def poll_once(conn: Connection) -> dict[str, int]:
    """Run one poll cycle. Returns counts for logging (entities, upserts, unmatched trips)."""
    raise NotImplementedError("Week 2")
