from datetime import date

import psycopg
import pytest

from yyc_transit.service_days import active_service_ids

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 11, 10), {"WKDY"}),  # regular Tuesday
        (date(2026, 11, 11), {"HOL"}),  # Remembrance Day: WKDY removed, HOL added
        (date(2026, 11, 14), set()),  # Saturday: no weekend service in the fixture
        (date(2026, 10, 30), set()),  # Friday before calendar start_date
        (date(2027, 1, 4), set()),  # Monday after calendar end_date
        (date(2026, 12, 31), {"WKDY"}),  # end_date is inclusive
    ],
)
def test_active_service_ids(db_conn: psycopg.Connection, day: date, expected: set[str]) -> None:
    assert active_service_ids(db_conn, day) == expected


def test_service_only_in_calendar_dates(db_conn: psycopg.Connection) -> None:
    # Real feeds often define one-off services only in calendar_dates.txt.
    with db_conn.transaction(force_rollback=True):
        db_conn.execute(
            "INSERT INTO calendar_dates (service_id, date, exception_type)"
            " VALUES ('SPECIAL', '2026-11-14', 1)"
        )
        assert active_service_ids(db_conn, date(2026, 11, 14)) == {"SPECIAL"}
