from datetime import date, datetime, timedelta

import psycopg
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests.rt_rows import NOW, clear_live, feed_status, local, prediction, rt_trip
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.tools.arrivals import next_arrivals

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]


@pytest.fixture(autouse=True)
def _fresh(db_conn: psycopg.Connection) -> None:
    clear_live(db_conn)
    feed_status(db_conn, "trip_updates", NOW - timedelta(seconds=10))


def test_live_prediction(db_conn: psycopg.Connection) -> None:
    prediction(db_conn, "T3_AM", 2, "S2", "R3", local(7, 45), 180)
    result = next_arrivals(db_conn, stop_id="S2", now=NOW)
    assert (result.stop_id, result.stop_name) == ("S2", "SB Centre ST S @ 8 AV SE")
    # T3_HOL (holiday service) and T3_LATE (01:05 tomorrow, beyond 3 h) are excluded.
    [a] = result.arrivals
    assert (a.route, a.headsign, a.status, a.delay_min) == ("3", "Downtown", "live", 3.0)
    assert a.scheduled == local(7, 42)
    assert a.predicted == local(7, 45)
    assert a.scheduled.utcoffset() == timedelta(hours=-6)  # local time for the model
    assert result.meta.is_stale is False


def test_schedule_only_without_prediction(db_conn: psycopg.Connection) -> None:
    [a] = next_arrivals(db_conn, stop_id="S2", now=NOW).arrivals
    assert (a.status, a.predicted, a.delay_min) == ("scheduled", None, None)


def test_stale_feed_hides_predictions(db_conn: psycopg.Connection) -> None:
    feed_status(db_conn, "trip_updates", NOW - timedelta(minutes=10))
    prediction(db_conn, "T3_AM", 2, "S2", "R3", local(7, 45), 180)
    result = next_arrivals(db_conn, stop_id="S2", now=NOW)
    [a] = result.arrivals
    assert (a.status, a.predicted) == ("scheduled", None)
    assert result.meta.is_stale is True


def test_no_feed_status_is_stale(db_conn: psycopg.Connection) -> None:
    db_conn.execute("DELETE FROM rt_feed_status")
    result = next_arrivals(db_conn, stop_id="S2", now=NOW)
    assert result.meta.is_stale is True
    assert result.meta.data_as_of is None
    assert len(result.arrivals) == 1


def test_cancelled_trip(db_conn: psycopg.Connection) -> None:
    rt_trip(db_conn, "T3_AM", "CANCELED", service_date=None)
    [a] = next_arrivals(db_conn, stop_id="S2", now=NOW).arrivals
    assert a.status == "cancelled"


def test_late_bus_still_shown_after_scheduled_time(db_conn: psycopg.Connection) -> None:
    # Scheduled 07:30 at S1, now 07:41, but predicted 07:40 (10 min late): still coming.
    prediction(db_conn, "T3_AM", 1, "S1", "R3", local(7, 40), 600)
    [a] = next_arrivals(db_conn, stop_id="S1", now=NOW).arrivals
    assert (a.status, a.delay_min) == ("live", 10.0)


def test_departed_bus_not_shown(db_conn: psycopg.Connection) -> None:
    assert next_arrivals(db_conn, stop_id="S1", now=NOW).arrivals == []


def test_after_midnight_trip_from_yesterdays_service(db_conn: psycopg.Connection) -> None:
    wed_1am = datetime(2026, 11, 11, 1, 0, tzinfo=CALGARY_TZ)
    feed_status(db_conn, "trip_updates", wed_1am)
    [a] = next_arrivals(db_conn, stop_id="S2", now=wed_1am).arrivals
    assert a.scheduled == local(1, 5, day=date(2026, 11, 11))
    assert a.route == "3"


def test_route_filter_by_name(db_conn: psycopg.Connection) -> None:
    assert next_arrivals(db_conn, stop_id="S3", route="3", now=NOW).arrivals == []
    [a] = next_arrivals(db_conn, stop_id="S3", route="Red Line", now=NOW).arrivals
    assert (a.route, a.scheduled) == ("Red Line (201)", local(8, 0))


def test_stop_code_accepted(db_conn: psycopg.Connection) -> None:
    assert next_arrivals(db_conn, stop_id="5300", now=NOW).stop_id == "S2"


def test_unknown_stop(db_conn: psycopg.Connection) -> None:
    with pytest.raises(ToolError, match="find_stops"):
        next_arrivals(db_conn, stop_id="S99", now=NOW)
