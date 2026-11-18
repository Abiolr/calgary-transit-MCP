# How it works

```
static GTFS zip ──nightly──▶ ingest ──▶ Postgres + PostGIS ◀── MCP server
GTFS-RT feeds   ──every 30s─▶ poller ──▶ live state + delay history
```

Two processes share one database:
- **Worker** (`yyc-transit-worker`): always on. It loads the static schedule at startup and
  nightly at 03:17, and polls the three GTFS-Realtime feeds every 30 s.
- **MCP server** (`yyc-transit-mcp`): read-only. Each tool is a plain function in
  `src/yyc_transit/tools/` that takes a database connection and returns a small Pydantic model.

## Static schedule

The City publishes a GTFS zip (10 MB, 62 MB unzipped) that is replaced every few months.
- **Atomic load:** the loader runs as one transaction (DELETE + COPY), so readers see the old
  schedule until the commit.
- **Skipped when unchanged:** a feed whose SHA-256 is already loaded is skipped.
- **Times past midnight:** stop times can be after 24:00 (`25:15:00` is 1:15 AM on the next
  calendar day, still the same service day). They're stored as seconds since the start of the
  service day.
- **Holidays:** these come from `calendar_dates.txt` exceptions. On Remembrance Day, weekday
  service is removed and Saturday service added. Every query goes through
  `service_days.active_service_ids(date)`.

Measured 2026-11-09 on an M-series MacBook, Postgres 16 + PostGIS 3.4 in Docker:

| | |
|---|---|
| Download | 1.5 s |
| Load (COPY + indexes, one transaction) | 5.4 s |
| stop_times | 927,070 |
| trips | 27,634 |
| stops | 6,213 |
| routes | 261 |

## Live feeds and delay history

Each poll replaces the live tables (`rt_*`) in one transaction, so readers never see half a
poll.

**Delay history** (`stop_delays`) keeps one row per stop visit, `(service_date, trip_id,
stop_sequence)`:
- A row is written when the vehicle is at the stop, or passed it within the last 10 minutes.
- Later polls refine it.
- Snapshots are never stored every 30 s, so history grows by tens of MB a day, not gigabytes.

`route_reliability` computes the on-time share (1 min early to 5 min late), the median and the
90th-percentile delay over the last 21 service days. It reports `enough_data: false` until it has
at least 200 observations over 3 days.

### Cleaning up Calgary's realtime feed

Most of the work is here. The feed, as seen in November 2026:

- **No `delay` field and no `start_date`.** Trip updates carry only absolute predicted times.
  The poller derives the service date and delay by matching each prediction against the static
  `stop_times`.
- **Evening predictions are a day ahead.** After 18:00 local, most predictions are stamped with
  the UTC date, so they're exactly +24 h. Differences are folded into ±12 h.
- **Junk timestamps.** Some times are near epoch 0, and some vehicle timestamps are from 1988.
  Anything before 2001 is dropped. Vehicle times more than 10 minutes from the feed header fall
  back to the header.
- **Split trips.** Since 2026-11-10, about 10% of trips arrive as two entities with the same id
  and overlapping stops. They're merged. Where the two copies disagree on a stop's time, by up to
  25 minutes, neither is trusted (`duplicate_conflicts`).
- **CTrain predictions are about an hour late.** It's as if the producer still uses UTC-7 after
  Alberta's move to permanent UTC-6: trains due within minutes are predicted an hour out.
  CTrain delays of 55–65 minutes are shifted back an hour and counted (`ctrain_hour_offsets`),
  so the fix stops applying once the City corrects the feed. Shifted predictions aren't
  recorded in the delay history yet, so CTrain lines don't have reliability numbers.
- **Route ids don't match.** RT `route_id` is a prefix of the static id (`306` vs `306-20800`),
  so routes are resolved through `trip_id`.
- **Alerts are HTML.** `header_text` is empty; the text is HTML in `description_text`, with the
  effect in a `data-effect` attribute.
- **Damaged files.** The portal often serves a damaged `.pb`: about 1 in 3 trip-update downloads
  on 2026-11-17. A copy a few seconds later is fine, so a damaged file is downloaded once more
  after 5 s. If that fails too, the error is recorded and the next poll tries again.
- **Stale data.** Each feed's header timestamp is checked. Stale data is never presented as live.

### Time zones

All times are America/Edmonton, which since November 2026 is permanently UTC-6.
- **Older timezone data is wrong.** It still switches to UTC-7 in winter, so the package
  requires `tzdata>=2026.5`.
- **No time zone conversion in SQL.** The PostGIS image's timezone data is older still (2024a),
  so all conversion happens in Python. A test enforces this.

One poll, measured 2026-11-09 around 23:00 local:

| | |
|---|---|
| Poll duration (3 downloads + database writes) | 1.7–9.4 s |
| Live predictions | ~18,000 |
| Predictions corrected for the +24 h bug | ~5,000 |
| Stop visits written to history | ~350 per poll |

## Database

Postgres 16 + PostGIS, plain SQL through psycopg 3 (no ORM). Schema changes are Alembic
migrations shipped inside the package (`yyc-transit-migrate`).

Notable indexes:
- `stop_times (stop_id, departure_s)` for arrivals;
- a GiST index on `stops.geom::geography` for "stops near me" in metres;
- `stop_delays (route_id, service_date)` for reliability;
- GIN indexes on alert `route_ids` / `stop_ids`.
