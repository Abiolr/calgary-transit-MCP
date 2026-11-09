"""GTFS time helpers.

GTFS stop times are "HH:MM:SS" measured from noon-minus-12h of the service day, and
can exceed 24:00:00 for trips that run past midnight (e.g. "25:15:00").
We store them as integer seconds since the start of the service day.

This module is implemented as a worked example of the project conventions:
small pure functions, type hints, and tests in tests/test_gtfs_time.py.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CALGARY_TZ = ZoneInfo("America/Edmonton")


def parse_gtfs_time(value: str) -> int:
    """Convert a GTFS 'H:MM:SS' / 'HH:MM:SS' string to seconds since service-day start."""
    parts = value.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"Invalid GTFS time: {value!r}")
    hours, minutes, seconds = (int(p) for p in parts)
    if not (0 <= minutes < 60 and 0 <= seconds < 60 and hours >= 0):
        raise ValueError(f"Invalid GTFS time: {value!r}")
    return hours * 3600 + minutes * 60 + seconds


def service_time_to_datetime(service_date: date, seconds: int) -> datetime:
    """Turn (service_date, seconds-since-service-day) into an aware Calgary datetime.

    Per the GTFS spec, the reference point is "noon minus 12h" on the service date in
    local time, which differs from midnight on DST-change days. Adding the offset to that
    reference keeps 25:15:00 and DST days correct.
    """
    # Do the arithmetic in UTC: Python's aware-datetime arithmetic is wall-clock based
    # within one tzinfo, which would silently ignore the DST shift.
    noon_utc = datetime.combine(service_date, time(12, 0), tzinfo=CALGARY_TZ).astimezone(UTC)
    reference = noon_utc - timedelta(hours=12)
    return (reference + timedelta(seconds=seconds)).astimezone(CALGARY_TZ)
