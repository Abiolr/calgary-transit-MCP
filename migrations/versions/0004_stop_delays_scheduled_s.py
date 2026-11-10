"""stop_delays.scheduled_s: the GTFS schedule time of day, for reliability windows.

The postgis image ships tzdata 2024a, which predates Alberta's permanent UTC-6 (Nov 2026),
so `AT TIME ZONE 'America/Edmonton'` in SQL is an hour off all winter. Windows (am_peak
etc.) now use the scheduled seconds since service-day start instead, computed in Python.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-10
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE stop_delays ADD COLUMN scheduled_s integer;

        -- Backfill history collected before this column existed (same static feed).
        UPDATE stop_delays d
        SET scheduled_s = coalesce(st.arrival_s, st.departure_s)
        FROM stop_times st
        WHERE st.trip_id = d.trip_id AND st.stop_sequence = d.stop_sequence;
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE stop_delays DROP COLUMN scheduled_s")
