"""Database URL handling (pure, no DB)."""

import pytest

from yyc_transit.config import sqlalchemy_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        # Railway's PostGIS template uses the short scheme; SQLAlchemy has no "postgres" dialect.
        ("postgres://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgresql://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgresql+psycopg://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        # Only the scheme is rewritten, even if "postgres://" appears later in the URL.
        ("postgres://u:p@h/db?x=postgres://", "postgresql+psycopg://u:p@h/db?x=postgres://"),
    ],
)
def test_sqlalchemy_url(url: str, expected: str) -> None:
    assert sqlalchemy_url(url) == expected


def test_sqlalchemy_url_rejects_other_schemes() -> None:
    with pytest.raises(ValueError, match="DATABASE_URL"):
        sqlalchemy_url("mysql://u:p@h/db")
