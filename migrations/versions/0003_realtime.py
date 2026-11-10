"""Realtime: live state (replaced every poll) and stop delay history (append/upsert).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-09
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- One row per feed: lets every tool report data_as_of / is_stale honestly.
        CREATE TABLE rt_feed_status (
            feed         text PRIMARY KEY,
            header_ts    timestamptz,
            fetched_at   timestamptz NOT NULL,
            entity_count integer,
            is_stale     boolean NOT NULL,
            error        text
        );

        CREATE TABLE rt_vehicles (
            vehicle_id  text PRIMARY KEY,
            trip_id     text,
            route_id    text,
            lat         double precision NOT NULL,
            lon         double precision NOT NULL,
            geom        geometry(Point, 4326)
                        GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint(lon, lat), 4326)) STORED,
            observed_at timestamptz NOT NULL
        );
        CREATE INDEX rt_vehicles_route_idx ON rt_vehicles (route_id);

        CREATE TABLE rt_trips (
            trip_id      text PRIMARY KEY,
            route_id     text,
            service_date date,
            relationship text NOT NULL
        );

        CREATE TABLE rt_stop_predictions (
            trip_id       text NOT NULL,
            stop_sequence integer NOT NULL,
            stop_id       text NOT NULL,
            route_id      text NOT NULL,
            service_date  date NOT NULL,
            predicted_at  timestamptz NOT NULL,
            delay_s       integer NOT NULL,
            PRIMARY KEY (trip_id, stop_sequence)
        );
        -- next_arrivals: "predictions at stop X after now".
        CREATE INDEX rt_stop_predictions_stop_idx ON rt_stop_predictions (stop_id, predicted_at);

        CREATE TABLE rt_alerts (
            alert_id     text PRIMARY KEY,
            effect       text,
            header       text NOT NULL,
            description  text,
            active_start timestamptz,
            active_end   timestamptz,
            route_ids    text[] NOT NULL,
            stop_ids     text[] NOT NULL
        );
        -- route_alerts filters with route_ids && ARRAY[...] / stop_ids && ARRAY[...].
        CREATE INDEX rt_alerts_routes_idx ON rt_alerts USING gin (route_ids);
        CREATE INDEX rt_alerts_stops_idx ON rt_alerts USING gin (stop_ids);

        -- History: ONE row per stop visit, upserted while the stop is still in the feed.
        -- This is what route_reliability aggregates; it is never replaced by a poll.
        CREATE TABLE stop_delays (
            service_date  date NOT NULL,
            trip_id       text NOT NULL,
            stop_sequence integer NOT NULL,
            route_id      text NOT NULL,
            stop_id       text NOT NULL,
            scheduled_at  timestamptz NOT NULL,
            observed_at   timestamptz NOT NULL,
            delay_s       integer NOT NULL,
            updated_at    timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (service_date, trip_id, stop_sequence)
        );
        -- route_reliability: one route over the last N service days.
        CREATE INDEX stop_delays_route_date_idx ON stop_delays (route_id, service_date);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE stop_delays;
        DROP TABLE rt_alerts;
        DROP TABLE rt_stop_predictions;
        DROP TABLE rt_trips;
        DROP TABLE rt_vehicles;
        DROP TABLE rt_feed_status;
        """
    )
