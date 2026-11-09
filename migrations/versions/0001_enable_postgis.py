"""Enable PostGIS.

The real schema is your first Claude Code task (PLAN.md, week 1).
Create it as 0002 with `uv run alembic revision -m "gtfs schema"` and write raw SQL
with op.execute(...).

Revision ID: 0001
Revises:
Create Date: 2026-11-08
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS postgis")
