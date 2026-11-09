"""Connection pool. One pool per process."""

from functools import lru_cache

from psycopg_pool import ConnectionPool

from yyc_transit.config import get_settings


@lru_cache
def get_pool() -> ConnectionPool:
    return ConnectionPool(get_settings().database_url, min_size=1, max_size=5, open=True)
