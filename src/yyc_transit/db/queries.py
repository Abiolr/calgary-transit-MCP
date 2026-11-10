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

# Example shape, once the stops table exists:
# FIND_STOPS_NEAR = """
#     SELECT stop_id, stop_name, ST_Y(geom) AS lat, ST_X(geom) AS lon,
#            ST_Distance(geom::geography, ST_MakePoint(%(lon)s, %(lat)s)::geography)::int
#              AS distance_m
#     FROM stops
#     WHERE ST_DWithin(geom::geography, ST_MakePoint(%(lon)s, %(lat)s)::geography, %(radius_m)s)
#     ORDER BY distance_m
#     LIMIT %(limit)s
# """
