# Realtime fixtures

Real City of Calgary GTFS-RT snapshots, captured 2026-11-09 21:55 local (03:55 UTC on
2026-11-10), matching the static feed loaded the same day (feed start 2026-10-13).
Re-capture occasionally; never fetch live feeds inside tests.

| File | Entities |
|---|---|
| `vehicle_positions.pb` | 287 |
| `trip_updates.pb` | 951 trips, 25,838 stop time updates |
| `alerts.pb` | 39 |

Quirks these snapshots capture (tests depend on them):
- Trip updates carry absolute `arrival.time` only: no `delay`, and `start_date` on just 1 trip.
- Captured after 18:00 local, so ~71% of predictions are **+24 h**: the producer stamps
  times with the UTC date instead of the local service date.
- 176 stop time updates have times near epoch 0; some vehicle timestamps are from 1988.
- RT `route_id` is the static `route_id` prefix (`306` vs `306-20800`, short name `MT`).
- 5 trip_ids and 4 vehicle trip_ids don't exist in the static feed.
- Every alert has an empty `header_text`; the text is HTML in `description_text`, with the
  effect in `<div data-effect="DETOUR">`.

Data: contains information licensed under the Open Government Licence – City of Calgary.
