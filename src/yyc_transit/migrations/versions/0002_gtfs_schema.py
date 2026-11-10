"""GTFS static schema.

One active feed at a time: the loader replaces table contents in a single transaction
and records each load in feed_versions.

No foreign keys between GTFS tables on purpose: real feeds occasionally ship dangling
references, and FKs slow the bulk load. The loader logs orphan counts instead.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-09
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE feed_versions (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            sha256          text NOT NULL,
            source          text NOT NULL,
            feed_start_date date,
            feed_end_date   date,
            row_counts      jsonb NOT NULL,
            load_seconds    numeric(10, 2) NOT NULL,
            loaded_at       timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE agency (
            agency_id       text PRIMARY KEY,
            agency_name     text NOT NULL,
            agency_url      text,
            agency_timezone text NOT NULL
        );

        CREATE TABLE routes (
            route_id         text PRIMARY KEY,
            agency_id        text,
            route_short_name text,
            route_long_name  text,
            route_type       smallint NOT NULL
        );
        -- People say "the 3", not "R3": tools look routes up by short name.
        CREATE INDEX routes_short_name_idx ON routes (route_short_name);

        CREATE TABLE stops (
            stop_id        text PRIMARY KEY,
            stop_code      text,
            stop_name      text NOT NULL,
            geom           geometry(Point, 4326) NOT NULL,
            location_type  smallint,
            parent_station text
        );
        -- find_stops filters with ST_DWithin(geom::geography, ...) for metre radii; the
        -- index must be on that same expression or the planner can't use it.
        CREATE INDEX stops_geog_idx ON stops USING gist ((geom::geography));

        CREATE TABLE calendar (
            service_id text PRIMARY KEY,
            monday     boolean NOT NULL,
            tuesday    boolean NOT NULL,
            wednesday  boolean NOT NULL,
            thursday   boolean NOT NULL,
            friday     boolean NOT NULL,
            saturday   boolean NOT NULL,
            sunday     boolean NOT NULL,
            start_date date NOT NULL,
            end_date   date NOT NULL
        );

        CREATE TABLE calendar_dates (
            service_id     text NOT NULL,
            date           date NOT NULL,
            exception_type smallint NOT NULL CHECK (exception_type IN (1, 2)),
            PRIMARY KEY (service_id, date)
        );
        -- active_service_ids looks exceptions up by date, not by service.
        CREATE INDEX calendar_dates_date_idx ON calendar_dates (date);

        CREATE TABLE trips (
            trip_id       text PRIMARY KEY,
            route_id      text NOT NULL,
            service_id    text NOT NULL,
            trip_headsign text,
            direction_id  smallint,
            block_id      text,
            shape_id      text
        );
        CREATE INDEX trips_route_idx ON trips (route_id);
        CREATE INDEX trips_service_idx ON trips (service_id);

        -- Times are seconds since service-day start (can exceed 86400 for after-midnight
        -- trips). NULL is allowed: non-timepoint stops may leave them blank.
        CREATE TABLE stop_times (
            trip_id       text NOT NULL,
            stop_sequence integer NOT NULL,
            stop_id       text NOT NULL,
            arrival_s     integer,
            departure_s   integer,
            PRIMARY KEY (trip_id, stop_sequence)
        );
        -- next_arrivals: "departures at stop X between t1 and t2". The hot path.
        CREATE INDEX stop_times_stop_departure_idx ON stop_times (stop_id, departure_s);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE stop_times;
        DROP TABLE trips;
        DROP TABLE calendar_dates;
        DROP TABLE calendar;
        DROP TABLE stops;
        DROP TABLE routes;
        DROP TABLE agency;
        DROP TABLE feed_versions;
        """
    )
