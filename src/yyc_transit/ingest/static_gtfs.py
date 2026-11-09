"""Load a static GTFS feed (zip or directory) into Postgres.

Week 1. Suggested approach (discuss in plan mode first):
- Load into staging tables with COPY, then swap in a single transaction so the MCP
  server never sees a half-loaded feed.
- Record a feed_versions row (hash of the zip, service date range, loaded_at).
- Convert stop_times to seconds-since-service-day with gtfs_time.parse_gtfs_time.
- Build stops.geom as a PostGIS point (SRID 4326).
"""

from pathlib import Path

from psycopg import Connection


def load_feed(conn: Connection, source: Path) -> str:
    """Load the feed at `source` and return the new feed_version id."""
    raise NotImplementedError("Week 1")


def download_feed(url: str, dest_dir: Path) -> Path:
    """Download the static GTFS zip to dest_dir and return its path."""
    raise NotImplementedError("Week 1")
