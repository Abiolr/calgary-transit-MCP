"""Settings loaded from environment / .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://transit:transit@localhost:5432/transit"

    gtfs_static_url: str = "https://data.calgary.ca/download/npk7-z3bj/application%2Fzip"
    gtfs_rt_vehicle_positions_url: str = (
        "https://data.calgary.ca/download/am7c-qe3u/application%2Foctet-stream"
    )
    gtfs_rt_trip_updates_url: str = (
        "https://data.calgary.ca/download/gs4m-mdc2/application%2Foctet-stream"
    )
    gtfs_rt_alerts_url: str = (
        "https://data.calgary.ca/download/jhgn-ynqj/application%2Foctet-stream"
    )

    rt_poll_seconds: int = 30
    rt_stale_after_seconds: int = 120
    timezone: str = "America/Edmonton"

    anthropic_api_key: str = ""
    agent_model: str = "claude-haiku-5-5"


@lru_cache
def get_settings() -> Settings:
    return Settings()


_POSTGRES_SCHEMES = ("postgresql+psycopg://", "postgresql://", "postgres://")


def sqlalchemy_url(url: str) -> str:
    """DATABASE_URL for SQLAlchemy (Alembic only) with the psycopg 3 driver.

    Hosts differ on the scheme: Railway's PostGIS template gives `postgres://`, which libpq
    accepts but SQLAlchemy doesn't (no "postgres" dialect).
    """
    for scheme in _POSTGRES_SCHEMES:
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url.removeprefix(scheme)
    raise ValueError(f"DATABASE_URL must start with one of {_POSTGRES_SCHEMES}")
