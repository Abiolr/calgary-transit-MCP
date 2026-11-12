"""poll_once against the gtfs_mini feed with synthetic GTFS-RT messages (no network)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from google.transit import gtfs_realtime_pb2 as pb

from yyc_transit.config import Settings
from yyc_transit.gtfs_time import CALGARY_TZ
from yyc_transit.realtime.poller import poll_once

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]

SETTINGS = Settings(
    gtfs_rt_vehicle_positions_url="mem://vp",
    gtfs_rt_trip_updates_url="mem://tu",
    gtfs_rt_alerts_url="mem://alerts",
    rt_stale_after_seconds=120,
)

# Tuesday 2026-11-10 07:41 local: WKDY service runs; T3_AM (07:30 S1, 07:42 S2) is mid-trip.
NOW = datetime(2026, 11, 10, 7, 41, tzinfo=CALGARY_TZ)


def _local(*args: int) -> int:
    return int(datetime(*args, tzinfo=CALGARY_TZ).timestamp())  # type: ignore[misc]


def _header(feed: pb.FeedMessage, at: datetime) -> None:
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(at.timestamp())


def trip_updates(at: datetime, trips: dict[str, list[tuple[int, str, int]]]) -> pb.FeedMessage:
    """trips: trip_id -> [(stop_sequence, stop_id, epoch seconds)]."""
    feed = pb.FeedMessage()
    _header(feed, at)
    for trip_id, stops in trips.items():
        e = feed.entity.add(id=trip_id)
        e.trip_update.trip.trip_id = trip_id
        for seq, stop_id, ts in stops:
            stu = e.trip_update.stop_time_update.add(stop_sequence=seq, stop_id=stop_id)
            stu.arrival.time = ts
            stu.departure.time = ts
    return feed


def vehicles(at: datetime) -> pb.FeedMessage:
    feed = pb.FeedMessage()
    _header(feed, at)
    e = feed.entity.add(id="v1")
    e.vehicle.vehicle.id = "8001"
    e.vehicle.trip.trip_id = "T3_AM"
    e.vehicle.position.latitude = 51.05
    e.vehicle.position.longitude = -114.06
    e.vehicle.timestamp = 577574912  # 1988, as seen in the real feed
    return feed


def alerts(at: datetime) -> pb.FeedMessage:
    feed = pb.FeedMessage()
    _header(feed, at)
    e = feed.entity.add(id="a1")
    e.alert.description_text.translation.add(
        text='<div data-effect="DETOUR"></div><p>Route 3 detoured. Use S2.</p>', language="en"
    )
    e.alert.informed_entity.add(route_id="3", stop_id="S1")  # RT uses "3", static "R3"
    return feed


def _fetcher(feeds: dict[str, pb.FeedMessage | Exception]) -> Callable[[str], pb.FeedMessage]:
    def fetch(url: str) -> pb.FeedMessage:
        value = feeds[url]
        if isinstance(value, Exception):
            raise value
        return value

    return fetch


def _standard_feeds(at: datetime) -> dict[str, pb.FeedMessage | Exception]:
    return {
        "mem://tu": trip_updates(
            at,
            {
                # S1 passed 3 min late (in the history window); S2 predicted 3 min late.
                "T3_AM": [
                    (1, "S1", _local(2026, 11, 10, 7, 33)),
                    (2, "S2", _local(2026, 11, 10, 7, 45)),
                ],
                # Producer's UTC-date bug: +24 h on a prediction 2 min late.
                "T201_AM": [(1, "S3", _local(2026, 11, 11, 8, 2))],
                "NOT_IN_STATIC": [(1, "S1", _local(2026, 11, 10, 7, 50))],
            },
        ),
        "mem://vp": vehicles(at),
        "mem://alerts": alerts(at),
    }


@pytest.fixture(autouse=True)
def _clean_history(db_conn: psycopg.Connection) -> None:
    db_conn.execute("DELETE FROM stop_delays")


def test_live_predictions_and_counts(db_conn: psycopg.Connection) -> None:
    counts = poll_once(
        db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW
    )
    assert counts["unmatched_trips"] == 1
    assert counts["utc_date_fixes"] == 1
    assert counts["stale_feeds"] == 0

    rows = db_conn.execute(
        "SELECT trip_id, stop_sequence, service_date::text, delay_s, predicted_at"
        " FROM rt_stop_predictions ORDER BY trip_id, stop_sequence"
    ).fetchall()
    assert [r[:4] for r in rows] == [
        ("T201_AM", 1, "2026-11-10", 120),
        ("T3_AM", 1, "2026-11-10", 180),
        ("T3_AM", 2, "2026-11-10", 180),
    ]
    # The +24 h prediction is stored at its corrected time.
    assert rows[0][4] == datetime(2026, 11, 10, 8, 2, tzinfo=CALGARY_TZ)


def test_history_only_for_stops_reached(db_conn: psycopg.Connection) -> None:
    poll_once(db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW)
    rows = db_conn.execute(
        "SELECT trip_id, stop_sequence, route_id, stop_id, delay_s, observed_at FROM stop_delays"
    ).fetchall()
    assert rows == [("T3_AM", 1, "R3", "S1", 180, datetime(2026, 11, 10, 7, 33, tzinfo=CALGARY_TZ))]


def test_history_upserts_instead_of_duplicating(db_conn: psycopg.Connection) -> None:
    poll_once(db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW)
    later = NOW + timedelta(seconds=30)
    feeds = _standard_feeds(later - timedelta(seconds=10))
    feeds["mem://tu"] = trip_updates(later, {"T3_AM": [(1, "S1", _local(2026, 11, 10, 7, 34))]})
    poll_once(db_conn, _fetcher(feeds), SETTINGS, later)
    rows = db_conn.execute("SELECT delay_s FROM stop_delays").fetchall()
    assert rows == [(240,)]


def test_after_midnight_trip_belongs_to_yesterdays_service(db_conn: psycopg.Connection) -> None:
    # Wednesday 01:10: T3_LATE's 25:05 stop is on Tuesday's service (WKDY is removed Wed).
    now = datetime(2026, 11, 11, 1, 10, tzinfo=CALGARY_TZ)
    feeds = _standard_feeds(now)
    feeds["mem://tu"] = trip_updates(now, {"T3_LATE": [(2, "S2", _local(2026, 11, 11, 1, 7))]})
    poll_once(db_conn, _fetcher(feeds), SETTINGS, now)
    row = db_conn.execute("SELECT service_date::text, delay_s FROM stop_delays").fetchone()
    assert row == ("2026-11-10", 120)


def test_vehicles_resolved_to_route_with_sane_timestamp(db_conn: psycopg.Connection) -> None:
    header = NOW - timedelta(seconds=10)
    poll_once(db_conn, _fetcher(_standard_feeds(header)), SETTINGS, NOW)
    row = db_conn.execute(
        "SELECT vehicle_id, route_id, round(ST_Y(geom)::numeric, 2)::float, observed_at"
        " FROM rt_vehicles"
    ).fetchone()
    assert row is not None
    assert row[:3] == ("8001", "R3", 51.05)
    assert row[3] == header.astimezone(UTC).replace(microsecond=0)


def test_alerts_mapped_to_static_route_ids(db_conn: psycopg.Connection) -> None:
    poll_once(db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW)
    row = db_conn.execute("SELECT effect, header, route_ids, stop_ids FROM rt_alerts").fetchone()
    assert row == ("DETOUR", "Route 3 detoured.", ["R3"], ["S1"])


def test_stale_feed_is_recorded_but_not_applied(db_conn: psycopg.Connection) -> None:
    poll_once(db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW)
    feeds = _standard_feeds(NOW - timedelta(seconds=10))
    feeds["mem://tu"] = trip_updates(NOW - timedelta(minutes=10), {"T3_AM": []})
    counts = poll_once(db_conn, _fetcher(feeds), SETTINGS, NOW)
    assert counts["stale_feeds"] == 1
    # Previous predictions are left in place (tools will flag them as stale).
    assert db_conn.execute("SELECT count(*) FROM rt_stop_predictions").fetchone() == (3,)
    status = db_conn.execute(
        "SELECT is_stale, error FROM rt_feed_status WHERE feed = 'trip_updates'"
    ).fetchone()
    assert status == (True, None)


def test_one_failing_feed_does_not_block_the_others(db_conn: psycopg.Connection) -> None:
    feeds = _standard_feeds(NOW - timedelta(seconds=10))
    feeds["mem://alerts"] = ConnectionError("City portal down")
    counts = poll_once(db_conn, _fetcher(feeds), SETTINGS, NOW)
    assert counts["feed_errors"] == 1
    assert db_conn.execute("SELECT count(*) FROM rt_stop_predictions").fetchone() == (3,)
    status = db_conn.execute("SELECT error FROM rt_feed_status WHERE feed = 'alerts'").fetchone()
    assert status is not None and "City portal down" in status[0]


def test_history_records_scheduled_time_of_day(db_conn: psycopg.Connection) -> None:
    poll_once(db_conn, _fetcher(_standard_feeds(NOW - timedelta(seconds=10))), SETTINGS, NOW)
    assert db_conn.execute("SELECT scheduled_s FROM stop_delays").fetchone() == (
        7 * 3600 + 30 * 60,
    )


def _blue_line_an_hour_late(at: datetime) -> dict[str, pb.FeedMessage | Exception]:
    # T201_AM is scheduled 08:00 (S3) and 08:24 (S4); the producer sends 08:59 and 09:23.
    feeds = _standard_feeds(at - timedelta(seconds=10))
    feeds["mem://tu"] = trip_updates(
        at,
        {
            "T201_AM": [
                (1, "S3", _local(2026, 11, 10, 8, 59)),
                (2, "S4", _local(2026, 11, 10, 9, 23)),
            ]
        },
    )
    return feeds


def test_ctrain_hour_offset_shifted_back_and_counted(db_conn: psycopg.Connection) -> None:
    # CTrain predictions arrive ~1 h late (checked 2026-11-11: the stop the feed lists next
    # is due within minutes, the feed says an hour from now). They're shifted back an hour.
    counts = poll_once(db_conn, _fetcher(_blue_line_an_hour_late(NOW)), SETTINGS, NOW)
    assert counts["ctrain_hour_offsets"] == 2
    rows = db_conn.execute(
        "SELECT stop_sequence, delay_s, predicted_at FROM rt_stop_predictions ORDER BY 1"
    ).fetchall()
    assert rows == [
        (1, -60, datetime(2026, 11, 10, 7, 59, tzinfo=CALGARY_TZ)),
        (2, -60, datetime(2026, 11, 10, 8, 23, tzinfo=CALGARY_TZ)),
    ]


def test_shifted_ctrain_predictions_stay_out_of_history(db_conn: psycopg.Connection) -> None:
    # Shifted, the train arrives at S3 at 07:59, inside the history window at 08:00. Whether
    # the residual ~1 min early is real is unconfirmed, so it isn't recorded as reliability.
    at = datetime(2026, 11, 10, 8, 0, tzinfo=CALGARY_TZ)
    counts = poll_once(db_conn, _fetcher(_blue_line_an_hour_late(at)), SETTINGS, at)
    assert counts["ctrain_hour_offsets"] == 2
    assert db_conn.execute(
        "SELECT count(*) FROM stop_delays WHERE trip_id = 'T201_AM'"
    ).fetchone() == (0,)


def test_ctrain_on_time_is_not_shifted(db_conn: psycopg.Connection) -> None:
    # Once the City fixes the feed, delays are near zero and the shift switches itself off.
    feeds = _standard_feeds(NOW - timedelta(seconds=10))
    feeds["mem://tu"] = trip_updates(NOW, {"T201_AM": [(1, "S3", _local(2026, 11, 10, 8, 2))]})
    counts = poll_once(db_conn, _fetcher(feeds), SETTINGS, NOW)
    assert counts["ctrain_hour_offsets"] == 0
    assert db_conn.execute("SELECT delay_s FROM rt_stop_predictions").fetchone() == (120,)


def test_bus_hour_late_is_kept(db_conn: psycopg.Connection) -> None:
    # The same delay on a bus is plausible (and buses don't show the offset), so keep it.
    feeds = _standard_feeds(NOW - timedelta(seconds=10))
    feeds["mem://tu"] = trip_updates(NOW, {"T3_AM": [(2, "S2", _local(2026, 11, 10, 8, 41))]})
    counts = poll_once(db_conn, _fetcher(feeds), SETTINGS, NOW)
    assert counts["ctrain_hour_offsets"] == 0
    assert db_conn.execute("SELECT delay_s FROM rt_stop_predictions").fetchone() == (3540,)


def test_fragmented_trip_does_not_break_the_poll(db_conn: psycopg.Connection) -> None:
    # The producer can send one trip as two entities (2026-11-10); rt_trips has one row
    # per trip, so this used to fail the whole poll with a UniqueViolation.
    feeds = _standard_feeds(NOW - timedelta(seconds=10))
    feed = trip_updates(NOW, {"T3_AM": [(1, "S1", _local(2026, 11, 10, 7, 33))]})
    e = feed.entity.add(id="T3_AM")
    e.trip_update.trip.trip_id = "T3_AM"
    for seq, stop_id, ts in [
        (1, "S1", _local(2026, 11, 10, 7, 33)),
        (2, "S2", _local(2026, 11, 10, 7, 45)),
    ]:
        stu = e.trip_update.stop_time_update.add(stop_sequence=seq, stop_id=stop_id)
        stu.arrival.time = ts
    feeds["mem://tu"] = feed
    counts = poll_once(db_conn, _fetcher(feeds), SETTINGS, NOW)
    assert counts["trips"] == 1
    assert counts["duplicate_conflicts"] == 0
    rows = db_conn.execute(
        "SELECT stop_sequence FROM rt_stop_predictions ORDER BY stop_sequence"
    ).fetchall()
    assert rows == [(1,), (2,)]
    assert db_conn.execute("SELECT count(*) FROM stop_delays").fetchone() == (1,)
