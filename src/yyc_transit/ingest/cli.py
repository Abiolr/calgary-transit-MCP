"""`yyc-transit-ingest`: load a static GTFS feed by hand and print what was loaded."""

import argparse
import tempfile
from pathlib import Path

import psycopg

from yyc_transit.config import get_settings
from yyc_transit.ingest.static_gtfs import download_feed, load_feed
from yyc_transit.log import configure_logging

SUMMARY = """
    SELECT id, source, feed_start_date, feed_end_date, row_counts, load_seconds, loaded_at
    FROM feed_versions WHERE id = %s
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a static GTFS feed into Postgres")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", type=Path, help="GTFS zip or directory")
    group.add_argument("--download", action="store_true", help="download the City feed")
    parser.add_argument("--keep", type=Path, help="with --download: save the zip in this directory")
    args = parser.parse_args()
    configure_logging()
    settings = get_settings()

    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.download:
            with tempfile.TemporaryDirectory() as tmp:
                zip_path = download_feed(settings.gtfs_static_url, args.keep or Path(tmp))
                feed_version = load_feed(conn, zip_path)
        else:
            feed_version = load_feed(conn, args.source)
        row = conn.execute(SUMMARY, (feed_version,)).fetchone()

    assert row is not None
    fid, source, start, end, counts, seconds, loaded_at = row
    print(f"feed_version {fid}  ({source})")
    print(f"  service dates : {start} to {end}")
    print(f"  load time     : {seconds}s  (loaded {loaded_at:%Y-%m-%d %H:%M})")
    for table, n in counts.items():
        print(f"  {table:<15}: {n:>10,}")


if __name__ == "__main__":
    main()
