"""All SQL lives here as named constants. Plain SQL, parameterized, no string formatting.

Fill these in as you build each tool (see PLAN.md).
"""

# --- Static ingest ------------------------------------------------------------------

LATEST_FEED_VERSION = """
    SELECT id, sha256 FROM feed_versions ORDER BY id DESC LIMIT 1
"""

# Tables the static loader replaces, children first (no FKs, but keep a sane order).
GTFS_TABLES = (
    "stop_times",
    "trips",
    "calendar_dates",
    "calendar",
    "stops",
    "routes",
    "agency",
)

CREATE_STOPS_STAGE = """
    CREATE TEMP TABLE stops_stage (
        stop_id text, stop_code text, stop_name text,
        stop_lat double precision, stop_lon double precision,
        location_type smallint, parent_station text
    ) ON COMMIT DROP
"""

# Generic nodes and boarding areas (location_type 3/4) may have no coordinates; they are
# useless to the tools, so they are skipped rather than stored with a fake point.
INSERT_STOPS_FROM_STAGE = """
    INSERT INTO stops (stop_id, stop_code, stop_name, geom, location_type, parent_station)
    SELECT stop_id, stop_code, stop_name,
           ST_SetSRID(ST_MakePoint(stop_lon, stop_lat), 4326),
           location_type, parent_station
    FROM stops_stage
    WHERE stop_lat IS NOT NULL AND stop_lon IS NOT NULL
"""

FEED_DATE_RANGE = """
    SELECT least(min(start_date), (SELECT min(date) FROM calendar_dates)),
           greatest(max(end_date), (SELECT max(date) FROM calendar_dates))
    FROM calendar
"""

ORPHAN_COUNTS = """
    SELECT
      (SELECT count(*) FROM stop_times st
         WHERE NOT EXISTS (SELECT 1 FROM trips t WHERE t.trip_id = st.trip_id))
        AS stop_times_without_trip,
      (SELECT count(*) FROM stop_times st
         WHERE NOT EXISTS (SELECT 1 FROM stops s WHERE s.stop_id = st.stop_id))
        AS stop_times_without_stop,
      (SELECT count(*) FROM trips t
         WHERE NOT EXISTS (SELECT 1 FROM routes r WHERE r.route_id = t.route_id))
        AS trips_without_route
"""

INSERT_FEED_VERSION = """
    INSERT INTO feed_versions
        (sha256, source, feed_start_date, feed_end_date, row_counts, load_seconds)
    VALUES (%(sha256)s, %(source)s, %(start)s, %(end)s, %(row_counts)s, %(load_seconds)s)
    RETURNING id
"""

# --- Service days -------------------------------------------------------------------

# Regular calendar service for that weekday and date range, plus services added on the
# day (exception_type 1), minus services removed on the day (exception_type 2).
# (A UNION B) EXCEPT C: set operators of equal precedence evaluate left to right.
ACTIVE_SERVICE_IDS = """
    SELECT service_id FROM calendar
    WHERE %(day)s::date BETWEEN start_date AND end_date
      AND CASE extract(isodow FROM %(day)s::date)
            WHEN 1 THEN monday    WHEN 2 THEN tuesday  WHEN 3 THEN wednesday
            WHEN 4 THEN thursday  WHEN 5 THEN friday   WHEN 6 THEN saturday
            WHEN 7 THEN sunday
          END
    UNION
    SELECT service_id FROM calendar_dates
    WHERE date = %(day)s::date AND exception_type = 1
    EXCEPT
    SELECT service_id FROM calendar_dates
    WHERE date = %(day)s::date AND exception_type = 2
"""

# --- Realtime poller ----------------------------------------------------------------

TRIPS_BY_ID = """
    SELECT t.trip_id, t.route_id, t.service_id, r.route_type
    FROM trips t JOIN routes r ON r.route_id = t.route_id
    WHERE t.trip_id = ANY(%(trip_ids)s)
"""

STOP_TIMES_FOR_TRIPS = """
    SELECT trip_id, stop_sequence, stop_id, coalesce(arrival_s, departure_s)
    FROM stop_times
    WHERE trip_id = ANY(%(trip_ids)s)
"""

# RT route ids are the static id's prefix ("306" for "306-20800"); the mini feed and other
# producers use the short name. Map all three spellings to the static route_id.
ROUTE_ID_SPELLINGS = """
    SELECT route_id, split_part(route_id, '-', 1), route_short_name FROM routes
"""

UPSERT_FEED_STATUS = """
    INSERT INTO rt_feed_status (feed, header_ts, fetched_at, entity_count, is_stale, error)
    VALUES (%(feed)s, %(header_ts)s, %(fetched_at)s, %(entity_count)s, %(is_stale)s, %(error)s)
    ON CONFLICT (feed) DO UPDATE SET
        header_ts    = coalesce(EXCLUDED.header_ts, rt_feed_status.header_ts),
        fetched_at   = EXCLUDED.fetched_at,
        entity_count = coalesce(EXCLUDED.entity_count, rt_feed_status.entity_count),
        is_stale     = EXCLUDED.is_stale,
        error        = EXCLUDED.error
"""

UPSERT_STOP_DELAY = """
    INSERT INTO stop_delays (service_date, trip_id, stop_sequence, route_id, stop_id,
                             scheduled_at, observed_at, delay_s, scheduled_s)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (service_date, trip_id, stop_sequence) DO UPDATE SET
        observed_at = EXCLUDED.observed_at,
        delay_s     = EXCLUDED.delay_s,
        updated_at  = now()
"""

# --- Tools: shared -------------------------------------------------------------------

STATIC_FEED_LOADED_AT = """
    SELECT loaded_at FROM feed_versions ORDER BY id DESC LIMIT 1
"""

FEED_HEADER_TS = """
    SELECT header_ts FROM rt_feed_status WHERE feed = %(feed)s
"""

ALL_ROUTES = """
    SELECT route_id, route_short_name, route_long_name FROM routes
"""

STOP_BY_ID_OR_CODE = """
    SELECT stop_id, stop_name FROM stops
    WHERE stop_id = %(stop)s OR stop_code = %(stop)s
    ORDER BY stop_id = %(stop)s DESC
    LIMIT 1
"""

# --- find_stops ----------------------------------------------------------------------

# Optional name filter: every pattern must match (patterns are Postgres regexes built by
# tools.stops.stop_name_patterns, never user text spliced into SQL).
FIND_STOPS_NEAR = """
    SELECT stop_id, stop_code, stop_name, ST_Y(geom), ST_X(geom),
           round(ST_Distance(geom::geography,
                             ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography))::int
             AS distance_m
    FROM stops
    WHERE ST_DWithin(geom::geography,
                     ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(radius_m)s)
      AND (%(patterns)s::text[] IS NULL OR stop_name ~* ALL(%(patterns)s::text[]))
      AND (%(route_id)s::text IS NULL OR EXISTS (
            SELECT 1 FROM stop_times st JOIN trips t ON t.trip_id = st.trip_id
            WHERE st.stop_id = stops.stop_id AND t.route_id = %(route_id)s))
    ORDER BY distance_m, stop_code
    LIMIT %(limit)s
"""

# Names with the query's words in the same order first ("Centre ST @ 16 AV" before
# "Centre AV @ 16 ST"), then shortest names, then stop code.
FIND_STOPS_BY_NAME = """
    SELECT stop_id, stop_code, stop_name, ST_Y(geom), ST_X(geom), NULL::int
    FROM stops
    WHERE stop_name ~* ALL(%(patterns)s::text[])
      AND (%(route_id)s::text IS NULL OR EXISTS (
            SELECT 1 FROM stop_times st JOIN trips t ON t.trip_id = st.trip_id
            WHERE st.stop_id = stops.stop_id AND t.route_id = %(route_id)s))
    ORDER BY
        -- "City Hall station": CTrain platforms before bus stops named "... LRT Station".
        %(prefer_rail)s AND EXISTS (
            SELECT 1 FROM stop_times st
            JOIN trips t ON t.trip_id = st.trip_id
            JOIN routes r ON r.route_id = t.route_id
            WHERE st.stop_id = stops.stop_id AND r.route_type = 0
        ) DESC,
        stop_name ~* %(ordered)s DESC, length(stop_name), stop_code
    LIMIT %(limit)s
"""

FIND_STOP_BY_CODE = """
    SELECT stop_id, stop_code, stop_name, ST_Y(geom), ST_X(geom), NULL::int
    FROM stops WHERE stop_code = %(code)s OR stop_id = %(code)s
    LIMIT %(limit)s
"""

ROUTES_AT_STOPS = """
    SELECT DISTINCT st.stop_id, r.route_short_name, r.route_long_name, r.route_type
    FROM stop_times st
    JOIN trips t ON t.trip_id = st.trip_id
    JOIN routes r ON r.route_id = t.route_id
    WHERE st.stop_id = ANY(%(stop_ids)s)
"""

# --- next_arrivals -------------------------------------------------------------------

# Scheduled departures at one stop for two candidate service dates (yesterday's covers
# after-midnight trips). day_start is the service day's "noon minus 12 h", computed in
# Python: no timezone conversion in SQL, the Postgres image's tzdata is outdated (CLAUDE.md).
NEXT_ARRIVALS = """
    WITH service(service_date, day_start, service_ids) AS (
        VALUES (%(day1)s::date, %(day1_start)s::timestamptz, %(services1)s::text[]),
               (%(day2)s::date, %(day2_start)s::timestamptz, %(services2)s::text[])
    ),
    scheduled AS (
        SELECT st.trip_id, st.stop_sequence, s.service_date, t.route_id,
               r.route_short_name, r.route_long_name, r.route_type, t.trip_headsign,
               s.day_start
                 + make_interval(secs => coalesce(st.departure_s, st.arrival_s)) AS scheduled_at
        FROM service s
        JOIN stop_times st ON st.stop_id = %(stop_id)s
        JOIN trips t ON t.trip_id = st.trip_id AND t.service_id = ANY(s.service_ids)
        JOIN routes r ON r.route_id = t.route_id
        WHERE coalesce(st.departure_s, st.arrival_s) IS NOT NULL
    )
    SELECT sc.route_short_name, sc.route_long_name, sc.route_type, sc.trip_headsign,
           sc.scheduled_at,
           p.predicted_at, p.delay_s, rt.relationship
    FROM scheduled sc
    LEFT JOIN rt_stop_predictions p
           ON %(use_live)s AND p.trip_id = sc.trip_id AND p.stop_sequence = sc.stop_sequence
          AND p.service_date = sc.service_date
    LEFT JOIN rt_trips rt
           ON %(use_live)s AND rt.trip_id = sc.trip_id
          AND (rt.service_date = sc.service_date OR rt.service_date IS NULL)
    WHERE (%(route_id)s::text IS NULL OR sc.route_id = %(route_id)s)
      AND coalesce(p.predicted_at, sc.scheduled_at) BETWEEN %(window_start)s AND %(window_end)s
    ORDER BY coalesce(p.predicted_at, sc.scheduled_at)
    LIMIT %(limit)s
"""

# --- route_alerts --------------------------------------------------------------------

ACTIVE_ALERTS = """
    SELECT a.header, a.effect, a.description, a.active_end,
           coalesce((SELECT array_agg(
                         ARRAY[r.route_short_name, r.route_long_name, r.route_type::text]
                         ORDER BY r.route_short_name)
                     FROM routes r WHERE r.route_id = ANY(a.route_ids)), '{}') AS routes
    FROM rt_alerts a
    WHERE (a.active_start IS NULL OR a.active_start <= %(now)s)
      AND (a.active_end IS NULL OR a.active_end >= %(now)s)
      AND (%(route_id)s::text IS NULL OR a.route_ids && ARRAY[%(route_id)s::text])
      AND (%(stop_id)s::text IS NULL OR a.stop_ids && ARRAY[%(stop_id)s::text])
    ORDER BY a.active_start DESC NULLS LAST, a.alert_id
    LIMIT %(limit)s
"""

# --- vehicles_on_route ---------------------------------------------------------------

# delay_s: the vehicle's trip's next upcoming prediction (PK prefix on trip_id).
VEHICLES_ON_ROUTE = """
    SELECT v.vehicle_id, t.trip_headsign, v.lat, v.lon, v.observed_at,
           (SELECT p.delay_s FROM rt_stop_predictions p
            WHERE p.trip_id = v.trip_id AND p.predicted_at >= %(now)s
            ORDER BY p.predicted_at LIMIT 1) AS delay_s,
           count(*) OVER () AS total
    FROM rt_vehicles v
    LEFT JOIN trips t ON t.trip_id = v.trip_id
    WHERE v.route_id = %(route_id)s
    ORDER BY t.trip_headsign NULLS LAST, v.vehicle_id
    LIMIT %(limit)s
"""

# --- route_reliability ---------------------------------------------------------------

# Window = scheduled GTFS time of day (seconds since service-day start), so no timezone
# math in SQL. Uses stop_delays_route_date_idx.
ROUTE_RELIABILITY = """
    SELECT count(*),
           count(DISTINCT service_date),
           avg(CASE WHEN delay_s BETWEEN -%(early_s)s AND %(late_s)s THEN 1.0 ELSE 0.0 END),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY delay_s),
           percentile_cont(0.9) WITHIN GROUP (ORDER BY delay_s),
           max(observed_at)
    FROM stop_delays
    WHERE route_id = %(route_id)s
      AND service_date > %(today)s::date - %(days)s::int
      AND service_date <= %(today)s::date
      AND scheduled_s >= %(hour_from)s * 3600
      AND scheduled_s < %(hour_to)s * 3600
"""
