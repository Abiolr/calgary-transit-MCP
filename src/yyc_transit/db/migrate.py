"""`yyc-transit-migrate`: create or upgrade the database schema to the latest version.

Works from an installed package (no alembic.ini needed): the migrations ship inside
yyc_transit, and the database comes from DATABASE_URL.
"""

from alembic import command
from alembic.config import Config

from yyc_transit.log import configure_logging

SCRIPT_LOCATION = "yyc_transit:migrations"


def alembic_config(url: str | None = None) -> Config:
    """Alembic config for the packaged migrations; `url` overrides DATABASE_URL."""
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_LOCATION)
    if url:
        # Config values go through configparser interpolation: escape % (URL-encoded passwords).
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def main() -> None:
    configure_logging()
    command.upgrade(alembic_config(), "head")


if __name__ == "__main__":
    main()
