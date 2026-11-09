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
