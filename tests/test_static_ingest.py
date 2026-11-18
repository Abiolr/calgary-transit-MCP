from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from yyc_transit.ingest.static_gtfs import load_feed

pytestmark = pytest.mark.db

EXPECTED_COUNTS = {
    "agency": 1,
    "routes": 2,
    "stops": 8,
    "trips": 4,
    "stop_times": 8,
    "calendar": 2,
    "calendar_dates": 2,
}


def _count(conn: psycopg.Connection, table: str) -> int:
    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
    row = conn.execute(query).fetchone()
    assert row is not None
    return row[0]


@pytest.mark.usefixtures("loaded_mini")
@pytest.mark.parametrize(("table", "expected"), EXPECTED_COUNTS.items())
def test_row_counts(db_conn: psycopg.Connection, table: str, expected: int) -> None:
    assert _count(db_conn, table) == expected


@pytest.mark.usefixtures("loaded_mini")
def test_after_midnight_stop_time_stored_as_seconds(db_conn: psycopg.Connection) -> None:
    row = db_conn.execute(
        "SELECT arrival_s, departure_s FROM stop_times WHERE trip_id = 'T3_LATE' AND stop_id = 'S2'"
    ).fetchone()
    assert row == (90300, 90300)  # 25:05:00


@pytest.mark.usefixtures("loaded_mini")
def test_stop_geometry_round_trips(db_conn: psycopg.Connection) -> None:
    row = db_conn.execute(
        "SELECT ST_Y(geom), ST_X(geom), ST_SRID(geom) FROM stops WHERE stop_id = 'S1'"
    ).fetchone()
    assert row is not None
    lat, lon, srid = row
    assert (round(lat, 4), round(lon, 4), srid) == (51.0675, -114.0620, 4326)


@pytest.mark.usefixtures("loaded_mini")
def test_calendar_dates_removal_loaded(db_conn: psycopg.Connection) -> None:
    row = db_conn.execute(
        "SELECT exception_type FROM calendar_dates"
        " WHERE service_id = 'WKDY' AND date = '2026-11-11'"
    ).fetchone()
    assert row == (2,)


def test_feed_version_recorded(db_conn: psycopg.Connection, loaded_mini: int) -> None:
    row = db_conn.execute(
        "SELECT feed_start_date::text, feed_end_date::text, row_counts, load_seconds"
        " FROM feed_versions WHERE id = %s",
        (loaded_mini,),
    ).fetchone()
    assert row is not None
    start, end, counts, seconds = row
    assert (start, end) == ("2026-11-01", "2026-12-31")
    assert counts == EXPECTED_COUNTS
    assert seconds >= 0


def test_reloading_same_feed_is_skipped(
    db_conn: psycopg.Connection, loaded_mini: int, gtfs_mini_dir: Path
) -> None:
    versions_before = _count(db_conn, "feed_versions")
    assert load_feed(db_conn, gtfs_mini_dir) == loaded_mini
    assert _count(db_conn, "feed_versions") == versions_before
    assert _count(db_conn, "stop_times") == 8


def test_new_feed_replaces_old_one(
    db_conn: psycopg.Connection, loaded_mini: int, gtfs_mini_dir: Path, tmp_path: Path
) -> None:
    # Same feed minus one route's trips: tables must be replaced, not appended to.
    feed = tmp_path / "feed"
    feed.mkdir()
    for f in gtfs_mini_dir.glob("*.txt"):
        lines = f.read_text().splitlines()
        if f.name in {"trips.txt", "stop_times.txt"}:
            lines = [ln for ln in lines if "T201" not in ln]
        (feed / f.name).write_text("\n".join(lines) + "\n")
    try:
        new_id = load_feed(db_conn, feed)
        assert new_id != loaded_mini
        assert _count(db_conn, "trips") == 3
        assert _count(db_conn, "stop_times") == 6
        assert _count(db_conn, "stops") == 8
    finally:
        # Reload the mini feed so later modules see the shared fixture state.
        load_feed(db_conn, gtfs_mini_dir)


@pytest.mark.usefixtures("loaded_mini")
def test_single_agency_feed_without_agency_id(db_conn: psycopg.Connection) -> None:
    # Calgary's agency.txt omits agency_id (allowed when there is one agency).
    row = db_conn.execute("SELECT agency_id, agency_name FROM agency").fetchone()
    assert row == ("Test Transit", "Test Transit")
