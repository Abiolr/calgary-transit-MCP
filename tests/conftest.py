from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

FIXTURES = Path(__file__).parent / "fixtures"
REPO_ROOT = Path(__file__).parent.parent


@pytest.fixture
def gtfs_mini_dir() -> Path:
    return FIXTURES / "gtfs_mini"


def alembic_config(url: str) -> Config:
    """Alembic config pointed at `url` instead of the DATABASE_URL from settings."""
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(scope="session")
def postgis_url() -> Iterator[str]:
    """A throwaway PostGIS database, migrated to head, for @pytest.mark.db tests (needs Docker)."""
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgis/postgis:16-3.4", driver=None) as pg:
        url = pg.get_connection_url()
        command.upgrade(alembic_config(url), "head")
        yield url


@pytest.fixture
def db_conn(postgis_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(postgis_url, autocommit=True) as conn:
        yield conn


@pytest.fixture(scope="module")
def loaded_mini(postgis_url: str) -> Iterator[int]:
    """Load tests/fixtures/gtfs_mini once per module; yields the feed_version id."""
    from yyc_transit.ingest.static_gtfs import load_feed

    with psycopg.connect(postgis_url, autocommit=True) as conn:
        yield load_feed(conn, FIXTURES / "gtfs_mini")
