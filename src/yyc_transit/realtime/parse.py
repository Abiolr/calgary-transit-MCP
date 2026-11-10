"""Turn GTFS-RT FeedMessages into small Pydantic models, cleaning up Calgary's quirks.

Pure functions only (no DB, no network) so they are tested against real snapshots in
tests/fixtures/rt/. See that README for the quirks handled here.
"""

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from typing import NamedTuple

from google.transit import gtfs_realtime_pb2 as pb
from pydantic import BaseModel

from yyc_transit.gtfs_time import service_time_to_datetime
from yyc_transit.realtime.feeds import feed_timestamp

# Anything before this is a producer bug (we see epoch-0-ish and 1988 timestamps).
MIN_VALID_TIME = datetime(2001, 1, 1, tzinfo=UTC)
# A vehicle timestamp further than this from the feed header is not trusted.
MAX_VEHICLE_CLOCK_SKEW = timedelta(minutes=10)
# Delays beyond this are matching errors (wrong service date, reused trip_id), not lateness.
MAX_PLAUSIBLE_DELAY_S = 90 * 60
MAX_HEADER_CHARS = 160

_DAY_S = 86_400
_TRIP_REL = pb.TripDescriptor.ScheduleRelationship
_STU_REL = pb.TripUpdate.StopTimeUpdate.ScheduleRelationship


class VehicleObs(BaseModel):
    vehicle_id: str
    trip_id: str | None
    lat: float
    lon: float
    observed_at: datetime


class StopPrediction(BaseModel):
    stop_sequence: int
    stop_id: str | None
    predicted_at: datetime


class TripUpdateObs(BaseModel):
    trip_id: str
    relationship: str  # SCHEDULED, CANCELED, ADDED, ...
    predictions: list[StopPrediction]
    conflicting_stops: int = 0  # stops dropped because the trip's fragments disagreed


class AlertObs(BaseModel):
    alert_id: str
    effect: str | None
    header: str
    description: str | None
    active_start: datetime | None
    active_end: datetime | None
    route_ids: list[str]  # as published in the RT feed, not yet mapped to static ids
    stop_ids: list[str]


class ResolvedDelay(NamedTuple):
    service_date: date
    delay_s: int
    predicted_at: datetime  # corrected for the +24 h bug
    day_shifted: bool  # True if the producer's date was off by a day


def _epoch(ts: int) -> datetime | None:
    if not ts:
        return None
    value = datetime.fromtimestamp(ts, UTC)
    return value if value >= MIN_VALID_TIME else None


# --- Vehicle positions -------------------------------------------------------------


def parse_vehicle_positions(feed: pb.FeedMessage) -> list[VehicleObs]:
    header = feed_timestamp(feed)
    vehicles: dict[str, VehicleObs] = {}
    for entity in feed.entity:
        if not entity.HasField("vehicle") or not entity.vehicle.HasField("position"):
            continue
        v = entity.vehicle
        observed = _epoch(v.timestamp)
        if header is not None and (
            observed is None or abs(observed - header) > MAX_VEHICLE_CLOCK_SKEW
        ):
            observed = header
        if observed is None:
            continue
        vehicle_id = v.vehicle.id or entity.id
        obs = VehicleObs(
            vehicle_id=vehicle_id,
            trip_id=v.trip.trip_id or None,
            lat=v.position.latitude,
            lon=v.position.longitude,
            observed_at=observed,
        )
        # Keep the freshest report if a vehicle appears twice.
        if vehicle_id not in vehicles or obs.observed_at > vehicles[vehicle_id].observed_at:
            vehicles[vehicle_id] = obs
    return list(vehicles.values())


# --- Trip updates ------------------------------------------------------------------


def _predicted_time(stu: pb.TripUpdate.StopTimeUpdate) -> datetime | None:
    for event in ("arrival", "departure"):
        if stu.HasField(event):
            value = _epoch(getattr(stu, event).time)
            if value is not None:
                return value
    return None


def parse_trip_updates(feed: pb.FeedMessage) -> list[TripUpdateObs]:
    """One TripUpdateObs per trip, in feed order, predictions sorted by stop_sequence.

    The producer can split one trip into several entities (same entity id and trip_id,
    overlapping stop ranges; seen from 2026-11-10). Fragments are merged. Where two
    fragments give the same stop different times, neither is trusted: the stop is dropped
    and counted in `conflicting_stops`.
    """
    relationships: dict[str, str] = {}
    by_trip: dict[str, dict[int, StopPrediction]] = {}
    conflicts: dict[str, set[int]] = {}
    for entity in feed.entity:
        if not entity.HasField("trip_update") or not entity.trip_update.trip.trip_id:
            continue
        tu = entity.trip_update
        trip_id = tu.trip.trip_id
        relationships.setdefault(trip_id, _TRIP_REL.Name(tu.trip.schedule_relationship))
        predictions = by_trip.setdefault(trip_id, {})
        conflicted = conflicts.setdefault(trip_id, set())
        for stu in tu.stop_time_update:
            if stu.schedule_relationship in (_STU_REL.SKIPPED, _STU_REL.NO_DATA):
                continue
            predicted = _predicted_time(stu)
            if predicted is None or stu.stop_sequence in conflicted:
                continue
            seen = predictions.get(stu.stop_sequence)
            if seen is not None and seen.predicted_at != predicted:
                del predictions[stu.stop_sequence]
                conflicted.add(stu.stop_sequence)
                continue
            predictions[stu.stop_sequence] = StopPrediction(
                stop_sequence=stu.stop_sequence,
                stop_id=stu.stop_id or (seen.stop_id if seen else None),
                predicted_at=predicted,
            )
    return [
        TripUpdateObs(
            trip_id=trip_id,
            relationship=relationships[trip_id],
            predictions=[p for _, p in sorted(predictions.items())],
            conflicting_stops=len(conflicts[trip_id]),
        )
        for trip_id, predictions in by_trip.items()
    ]


def resolve_delay(
    predicted_at: datetime, scheduled_s: int, service_dates: Iterable[date]
) -> ResolvedDelay | None:
    """Match a prediction to one of the trip's active service dates and compute its delay.

    The producer sometimes stamps times with the UTC date (+24 h in the evening), so the
    raw difference is folded into ±12 h. Among candidates, the smallest delay wins; ties
    (a daily service matches both yesterday and today) go to the date that needed no fold.
    """
    best: ResolvedDelay | None = None
    best_key: tuple[int, int] | None = None
    for day in service_dates:
        scheduled_at = service_time_to_datetime(day, scheduled_s)
        raw = int((predicted_at - scheduled_at).total_seconds())
        folded = (raw + _DAY_S // 2) % _DAY_S - _DAY_S // 2
        key = (abs(folded), abs(raw))
        if best_key is None or key < best_key:
            best_key = key
            best = ResolvedDelay(
                service_date=day,
                delay_s=folded,
                predicted_at=scheduled_at + timedelta(seconds=folded),
                day_shifted=folded != raw,
            )
    if best is None or abs(best.delay_s) > MAX_PLAUSIBLE_DELAY_S:
        return None
    return best


# --- Alerts ------------------------------------------------------------------------


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("p", "div", "br", "ul", "ol"):
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(html: str) -> str:
    """Alert descriptions are HTML; tools return plain text (fewer tokens, no markup)."""
    parser = _TextExtractor()
    parser.feed(html)
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line and line != "-")


_EFFECT_ATTR = re.compile(r'data-effect="([A-Z_]+)"')


def _translation(text: pb.TranslatedString) -> str:
    for t in text.translation:
        if t.text.strip() and t.language in ("", "en"):
            return t.text
    return ""


def _derive_header(description: str) -> str:
    first = description.split("\n", 1)[0]
    match = re.match(r"(.+?[.!?])(\s|$)", first)
    header = match.group(1) if match else first
    if len(header) > MAX_HEADER_CHARS:
        header = header[: MAX_HEADER_CHARS - 1].rstrip() + "…"
    return header


def parse_alerts(feed: pb.FeedMessage) -> list[AlertObs]:
    alerts: list[AlertObs] = []
    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        a = entity.alert
        raw_description = _translation(a.description_text)
        description = html_to_text(raw_description) or None
        effect_match = _EFFECT_ATTR.search(raw_description)
        if effect_match:
            effect: str | None = effect_match.group(1)
        elif a.HasField("effect") and a.effect != pb.Alert.UNKNOWN_EFFECT:
            effect = pb.Alert.Effect.Name(a.effect)
        else:
            effect = None
        header = html_to_text(_translation(a.header_text)) or _derive_header(description or "")
        periods = list(a.active_period)
        starts = [s for p in periods if (s := _epoch(p.start)) is not None]
        ends = [e for p in periods if (e := _epoch(p.end)) is not None]
        alerts.append(
            AlertObs(
                alert_id=entity.id,
                effect=effect,
                header=header or "Service alert",
                description=description,
                active_start=min(starts) if starts else None,
                active_end=max(ends) if ends else None,
                route_ids=list(
                    dict.fromkeys(ie.route_id for ie in a.informed_entity if ie.route_id)
                ),
                stop_ids=list(dict.fromkeys(ie.stop_id for ie in a.informed_entity if ie.stop_id)),
            )
        )
    return alerts
