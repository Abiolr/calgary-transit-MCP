from collections.abc import Iterator
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def gtfs_mini_dir() -> Path:
    return FIXTURES / "gtfs_mini"


@pytest.fixture(scope="session")
def postgis_url() -> Iterator[str]:
    """A throwaway PostGIS database for @pytest.mark.db tests (needs Docker).

    Week 1: after this, run Alembic migrations against it and yield a connection fixture.
    """
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgis/postgis:16-3.4", driver=None) as pg:
        yield pg.get_connection_url()
