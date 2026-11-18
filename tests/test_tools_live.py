"""route_alerts and vehicles_on_route."""

from datetime import timedelta

import psycopg
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests.rt_rows import NOW, clear_live, feed_status, local, prediction
from yyc_transit.tools.alerts import route_alerts
from yyc_transit.tools.vehicles import vehicles_on_route

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]


def _alert(
    conn: psycopg.Connection,
    alert_id: str,
    header: str,
    route_ids: list[str],
    stop_ids: list[str],
    start_offset_h: int,
    end_offset_h: int,
    description: str = "Details.",
) -> None:
    conn.execute(
        "INSERT INTO rt_alerts VALUES (%s, 'DETOUR', %s, %s, %s, %s, %s, %s)",
        (
            alert_id,
            header,
            description,
            NOW + timedelta(hours=start_offset_h),
            NOW + timedelta(hours=end_offset_h),
            route_ids,
            stop_ids,
        ),
    )


@pytest.fixture(autouse=True)
def _live(db_conn: psycopg.Connection) -> None:
    clear_live(db_conn)
    for feed in ("alerts", "vehicle_positions", "trip_updates"):
        feed_status(db_conn, feed, NOW - timedelta(seconds=10))
    _alert(db_conn, "a1", "Route 3 detour", ["R3"], ["S1"], -24, 24, "x" * 2000)
    _alert(db_conn, "a2", "Red Line delays", ["R201"], [], -1, 2)
    _alert(db_conn, "a3", "Old route 3 closure", ["R3"], [], -48, -1)  # expired
    db_conn.execute(
        "INSERT INTO rt_vehicles (vehicle_id, trip_id, route_id, lat, lon, observed_at) VALUES"
        " ('8001', 'T3_AM', 'R3', 51.0512345, -114.0612345, %(t)s),"
        " ('9001', 'T201_AM', 'R201', 51.04, -114.06, %(t)s)",
        {"t": NOW - timedelta(seconds=20)},
    )


# --- route_alerts ------------------------------------------------------------------


def test_alerts_for_route(db_conn: psycopg.Connection) -> None:
    result = route_alerts(db_conn, route="3", now=NOW)
    [a] = result.alerts
    assert (a.header, a.effect, a.routes) == ("Route 3 detour", "DETOUR", ["3"])
    assert a.active_until == NOW + timedelta(hours=24)
    assert result.meta.is_stale is False


@pytest.mark.parametrize("stop", ["S1", "4585"])
def test_alerts_for_stop_id_or_code(db_conn: psycopg.Connection, stop: str) -> None:
    assert [a.header for a in route_alerts(db_conn, stop_id=stop, now=NOW).alerts] == [
        "Route 3 detour"
    ]


def test_all_active_alerts_newest_first(db_conn: psycopg.Connection) -> None:
    alerts = route_alerts(db_conn, now=NOW).alerts
    assert [(a.header, a.routes) for a in alerts] == [
        ("Red Line delays", ["Red Line (201)"]),
        ("Route 3 detour", ["3"]),
    ]


def test_long_description_truncated(db_conn: psycopg.Connection) -> None:
    [a] = route_alerts(db_conn, route="3", now=NOW).alerts
    assert a.description is not None and len(a.description) <= 500


def test_alerts_unknown_route(db_conn: psycopg.Connection) -> None:
    with pytest.raises(ToolError):
        route_alerts(db_conn, route="999", now=NOW)


# --- vehicles_on_route -------------------------------------------------------------


def test_vehicles_on_route(db_conn: psycopg.Connection) -> None:
    prediction(db_conn, "T3_AM", 2, "S2", "R3", local(7, 45), 180)
    result = vehicles_on_route(db_conn, route="route 3", now=NOW)
    assert (result.route, result.total) == ("3", 1)
    [v] = result.vehicles
    assert (v.vehicle_id, v.headsign, v.delay_min) == ("8001", "Downtown", 3.0)
    assert (v.lat, v.lon) == (51.05123, -114.06123)
    assert v.updated_at.utcoffset() == timedelta(hours=-6)


def test_vehicles_stale_feed_flagged(db_conn: psycopg.Connection) -> None:
    feed_status(db_conn, "vehicle_positions", NOW - timedelta(minutes=30))
    assert vehicles_on_route(db_conn, route="201", now=NOW).meta.is_stale is True


def test_vehicles_none_running(db_conn: psycopg.Connection) -> None:
    db_conn.execute("DELETE FROM rt_vehicles")
    result = vehicles_on_route(db_conn, route="3", now=NOW)
    assert (result.total, result.vehicles) == (0, [])
