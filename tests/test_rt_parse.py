"""Parsing the GTFS-RT feeds, against real snapshots in tests/fixtures/rt/ (no network)."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from google.transit import gtfs_realtime_pb2

from yyc_transit.gtfs_time import CALGARY_TZ, parse_gtfs_time, service_time_to_datetime
from yyc_transit.realtime.feeds import feed_timestamp, parse_feed
from yyc_transit.realtime.parse import (
    MIN_VALID_TIME,
    html_to_text,
    parse_alerts,
    parse_trip_updates,
    parse_vehicle_positions,
    resolve_delay,
)

RT = Path(__file__).parent / "fixtures" / "rt"


def _load(name: str) -> gtfs_realtime_pb2.FeedMessage:
    return parse_feed((RT / f"{name}.pb").read_bytes())


# --- Vehicle positions -------------------------------------------------------------


def test_vehicle_positions_snapshot() -> None:
    feed = _load("vehicle_positions")
    vehicles = parse_vehicle_positions(feed)
    assert len(vehicles) == 287
    v = next(v for v in vehicles if v.vehicle_id == "8575")
    assert v.trip_id == "75670269"
    assert (round(v.lat, 4), round(v.lon, 4)) == (51.0777, -113.9667)


def test_bogus_vehicle_timestamp_falls_back_to_header() -> None:
    feed = _load("vehicle_positions")
    header = feed_timestamp(feed)
    assert header is not None
    # Vehicle 8575 reports a 1988 timestamp in this snapshot.
    v = next(v for v in parse_vehicle_positions(feed) if v.vehicle_id == "8575")
    assert v.observed_at == header
    # Every vehicle ends up within 10 minutes of the feed header.
    for v in parse_vehicle_positions(feed):
        assert abs((v.observed_at - header).total_seconds()) <= 600


# --- Trip updates ------------------------------------------------------------------


def test_trip_updates_snapshot() -> None:
    trips = parse_trip_updates(_load("trip_updates"))
    assert len(trips) == 951
    t = next(t for t in trips if t.trip_id == "75670269")
    assert t.relationship == "SCHEDULED"
    first = t.predictions[0]
    assert (first.stop_sequence, first.stop_id) == (30, "4339")
    assert first.predicted_at == datetime.fromtimestamp(1794369274, UTC)


def test_trip_updates_drop_epoch_times_and_no_data() -> None:
    trips = parse_trip_updates(_load("trip_updates"))
    predictions = [p for t in trips for p in t.predictions]
    assert all(p.predicted_at >= MIN_VALID_TIME for p in predictions)
    # 25,838 updates minus 29 NO_DATA (no times) minus 58 with both times near epoch 0.
    # Another 118 have a bogus arrival but a valid departure; those fall back to departure.
    assert len(predictions) == 25838 - 29 - 58


def test_cancelled_trips_kept_with_relationship() -> None:
    trips = parse_trip_updates(_load("trip_updates"))
    assert sum(t.relationship == "CANCELED" for t in trips) == 4


# --- Alerts ------------------------------------------------------------------------


def test_alerts_snapshot() -> None:
    alerts = parse_alerts(_load("alerts"))
    assert len(alerts) == 39
    a = next(a for a in alerts if a.alert_id == "202951")
    assert a.effect == "DETOUR"
    assert a.route_ids == ["8"]
    assert a.stop_ids == ["9619", "3407", "3406"]
    assert a.active_start == datetime.fromtimestamp(1793624400, UTC)
    assert a.active_end == datetime.fromtimestamp(1794358800, UTC)
    assert a.description is not None
    assert "<" not in a.description and "Children\u2019s Hospital" in a.description


def test_empty_alert_header_derived_from_description() -> None:
    for a in parse_alerts(_load("alerts")):
        assert a.header, a.alert_id
        assert len(a.header) <= 160
    a = next(a for a in parse_alerts(_load("alerts")) if a.alert_id == "202951")
    assert a.header.startswith("Starting Monday, November 2 at 7 a.m.")


def test_html_to_text() -> None:
    html = "<p>One &amp; two</p>\n<ul>\n  <li>Stop   A</li><li>Stop B</li></ul>"
    assert html_to_text(html) == "One & two\n- Stop A\n- Stop B"


# --- Delay resolution --------------------------------------------------------------

TUE = date(2026, 11, 10)
MON = date(2026, 11, 9)


def _at(day: date, gtfs_time: str, plus_s: int = 0) -> datetime:
    return service_time_to_datetime(day, parse_gtfs_time(gtfs_time)) + timedelta(seconds=plus_s)


def test_resolve_delay_on_time_and_late() -> None:
    sched = parse_gtfs_time("07:30:00")
    r = resolve_delay(_at(TUE, "07:30:00", 180), sched, [MON, TUE])
    assert r is not None
    assert (r.service_date, r.delay_s, r.day_shifted) == (TUE, 180, False)


def test_resolve_delay_fixes_utc_date_bug() -> None:
    # At 21:55 local the producer stamps predictions with tomorrow's (UTC) date.
    sched = parse_gtfs_time("21:54:00")
    bugged = _at(TUE, "21:54:00", -60) + timedelta(days=1)
    r = resolve_delay(bugged, sched, [MON, TUE])
    assert r is not None
    assert (r.service_date, r.delay_s, r.day_shifted) == (TUE, -60, True)
    assert r.predicted_at == _at(TUE, "21:54:00", -60)


def test_resolve_delay_after_midnight_uses_yesterdays_service() -> None:
    # 25:05 on Tuesday's service runs at 01:05 Wednesday; it's Wednesday now.
    wed = date(2026, 11, 11)
    sched = parse_gtfs_time("25:05:00")
    predicted = datetime(2026, 11, 11, 1, 7, tzinfo=CALGARY_TZ)
    r = resolve_delay(predicted, sched, [TUE, wed])
    assert r is not None
    assert (r.service_date, r.delay_s) == (TUE, 120)


def test_resolve_delay_rejects_implausible() -> None:
    sched = parse_gtfs_time("07:30:00")
    assert resolve_delay(_at(TUE, "07:30:00", 2 * 3600), sched, [TUE]) is None


def test_resolve_delay_without_active_service() -> None:
    assert resolve_delay(_at(TUE, "07:30:00"), parse_gtfs_time("07:30:00"), []) is None


@pytest.mark.parametrize("day", [date(2025, 11, 2), date(2026, 3, 8)])
def test_resolve_delay_on_dst_days(day: date) -> None:
    sched = parse_gtfs_time("08:00:00")
    r = resolve_delay(_at(day, "08:00:00", 90), sched, [day - timedelta(days=1), day])
    assert r is not None
    assert (r.service_date, r.delay_s) == (day, 90)
