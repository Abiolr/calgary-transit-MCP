from datetime import date, datetime, timedelta

import pytest

from yyc_transit.gtfs_time import CALGARY_TZ, parse_gtfs_time, service_time_to_datetime


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("00:00:00", 0),
        ("7:05:30", 7 * 3600 + 5 * 60 + 30),
        ("23:59:59", 86399),
        ("25:15:00", 25 * 3600 + 15 * 60),  # after midnight, same service day
    ],
)
def test_parse_gtfs_time(value: str, expected: int) -> None:
    assert parse_gtfs_time(value) == expected


@pytest.mark.parametrize("value", ["", "12:00", "12:60:00", "aa:bb:cc", "-1:00:00"])
def test_parse_gtfs_time_rejects_invalid(value: str) -> None:
    with pytest.raises(ValueError):
        parse_gtfs_time(value)


def test_after_midnight_lands_on_next_calendar_day() -> None:
    result = service_time_to_datetime(date(2026, 11, 9), parse_gtfs_time("25:15:00"))
    assert result == datetime(2026, 11, 10, 1, 15, tzinfo=CALGARY_TZ)


def test_fall_back_day_uses_noon_minus_12h() -> None:
    # 2025-11-02: clocks fell back at 02:00 in Calgary, so the day was 25 hours long.
    # Per the GTFS spec, times count from "noon minus 12h", which that day is 01:00 local,
    # not midnight. So 12:00:00 is still wall-clock noon, but 00:00:00 is 01:00.
    day = date(2025, 11, 2)
    assert service_time_to_datetime(day, parse_gtfs_time("12:00:00")).hour == 12
    assert service_time_to_datetime(day, parse_gtfs_time("00:00:00")).hour == 1


def test_spring_forward_day_uses_noon_minus_12h() -> None:
    # 2026-03-08: a 23-hour day, so "noon minus 12h" is 23:00 the previous evening.
    day = date(2026, 3, 8)
    assert service_time_to_datetime(day, parse_gtfs_time("12:00:00")).hour == 12
    assert service_time_to_datetime(day, parse_gtfs_time("00:00:00")) == datetime(
        2026, 3, 7, 23, 0, tzinfo=CALGARY_TZ
    )


def test_tzdata_knows_alberta_stopped_changing_clocks() -> None:
    # Alberta stays on UTC-6 year-round from November 2026. Outdated tzdata (common in
    # slim Docker images) would still say UTC-7 in winter and shift every time by an hour.
    winter = datetime(2027, 1, 15, 12, 0, tzinfo=CALGARY_TZ)
    assert winter.utcoffset() == timedelta(hours=-6)
