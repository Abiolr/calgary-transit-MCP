import psycopg
import pytest
from alembic import command

from tests.conftest import alembic_config

pytestmark = pytest.mark.db

GTFS_TABLES = {
    "feed_versions",
    "agency",
    "routes",
    "stops",
    "calendar",
    "calendar_dates",
    "trips",
    "stop_times",
    # 0003 realtime
    "rt_feed_status",
    "rt_vehicles",
    "rt_trips",
    "rt_stop_predictions",
    "rt_alerts",
    "stop_delays",
}


def _tables(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    return {r[0] for r in rows}


def test_head_creates_gtfs_tables(db_conn: psycopg.Connection) -> None:
    assert _tables(db_conn) >= GTFS_TABLES


def test_downgrade_and_upgrade_round_trip(postgis_url: str, db_conn: psycopg.Connection) -> None:
    cfg = alembic_config(postgis_url)
    try:
        command.downgrade(cfg, "0001")
        assert not (_tables(db_conn) & GTFS_TABLES)
    finally:
        command.upgrade(cfg, "head")
    assert _tables(db_conn) >= GTFS_TABLES


def test_spatial_index_on_geography_expression(db_conn: psycopg.Connection) -> None:
    (indexdef,) = db_conn.execute(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'stops_geog_idx'"
    ).fetchone() or (None,)
    assert indexdef is not None
    assert "gist" in indexdef and "geography" in indexdef


def test_queries_never_convert_timezones_in_sql() -> None:
    # The postgis image's tzdata (2024a) predates Alberta's permanent UTC-6, so Postgres
    # gets Calgary local time wrong by an hour all winter. Do timezone math in Python.
    from yyc_transit.db import queries

    offenders = [
        name
        for name, value in vars(queries).items()
        if isinstance(value, str) and "AT TIME ZONE" in value.upper()
    ]
    assert offenders == []
