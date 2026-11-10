from datetime import date, timedelta

import psycopg
import pytest

from tests.rt_rows import NOW, TUE, clear_live, local
from yyc_transit.tools.reliability import compare_routes, route_reliability

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]

MON = date(2026, 11, 9)
AM_DELAYS = [0, 60, 300, 301, -61, -60, 120, 900]  # 5 of 8 on time (-60..+300)


def _visit(
    conn: psycopg.Connection, day: date, seq: int, hour: int, delay_s: int, route: str = "R3"
) -> None:
    scheduled = local(hour, 0, day=day)
    conn.execute(
        "INSERT INTO stop_delays (service_date, trip_id, stop_sequence, route_id, stop_id,"
        " scheduled_at, observed_at, delay_s, scheduled_s)"
        " VALUES (%s, 'T', %s, %s, 'S1', %s, %s, %s, %s)",
        (day, seq, route, scheduled, scheduled + timedelta(seconds=delay_s), delay_s, hour * 3600),
    )


@pytest.fixture(autouse=True)
def _history(db_conn: psycopg.Connection) -> None:
    clear_live(db_conn)
    for i, delay in enumerate(AM_DELAYS):
        _visit(db_conn, TUE, i, 7, delay)
    for i in range(4):
        _visit(db_conn, MON, 100 + i, 19, 0)  # evening
    _visit(db_conn, MON, 200, 9, 0)  # 09:00 belongs to midday, not am_peak
    _visit(db_conn, TUE - timedelta(days=30), 300, 7, 5000)  # outside 21 days


def test_am_peak_stats(db_conn: psycopg.Connection) -> None:
    r = route_reliability(db_conn, route="3", window="am_peak", now=NOW)
    assert (r.route, r.window, r.days_requested) == ("3", "am_peak", 21)
    assert (r.observations, r.days_of_data) == (8, 1)
    assert r.on_time_pct == 62.5
    assert r.median_delay_min == 1.5  # median of sorted delays: (60 + 120) / 2 s
    assert r.p90_delay_min == 8.0  # 301 + 0.3 * (900 - 301) = 480.7 s
    assert r.enough_data is False
    assert r.meta.data_as_of is not None


def test_all_day_and_old_rows_excluded(db_conn: psycopg.Connection) -> None:
    r = route_reliability(db_conn, route="3", now=NOW)
    assert (r.observations, r.days_of_data) == (13, 2)


@pytest.mark.parametrize(("window", "n"), [("midday", 1), ("evening", 4), ("pm_peak", 0)])
def test_windows_use_local_scheduled_hour(db_conn: psycopg.Connection, window: str, n: int) -> None:
    assert route_reliability(db_conn, route="3", window=window, now=NOW).observations == n  # type: ignore[arg-type]


def test_no_history_yet(db_conn: psycopg.Connection) -> None:
    r = route_reliability(db_conn, route="Red Line", now=NOW)
    assert (r.observations, r.days_of_data, r.on_time_pct, r.enough_data) == (0, 0, None, False)
    assert r.meta.data_as_of is None


def test_enough_data_threshold(db_conn: psycopg.Connection) -> None:
    for day_back in range(3):
        for i in range(70):
            _visit(db_conn, TUE - timedelta(days=day_back), 1000 + i, 12, 0, route="R201")
    assert route_reliability(db_conn, route="201", now=NOW).enough_data is True


def test_compare_routes(db_conn: psycopg.Connection) -> None:
    result = compare_routes(db_conn, route_a="3", route_b="201", window="am_peak", now=NOW)
    assert [(r.route, r.observations) for r in result.routes] == [("3", 8), ("201", 0)]
    assert result.meta.attribution
