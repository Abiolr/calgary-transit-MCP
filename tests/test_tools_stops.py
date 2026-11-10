import psycopg
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from yyc_transit.tools.stops import find_stops

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("loaded_mini")]


def _ids(result: object) -> list[str]:
    return [s.stop_id for s in result.stops]  # type: ignore[attr-defined]


def test_by_name_finds_both_bays_not_116_av(db_conn: psycopg.Connection) -> None:
    result = find_stops(db_conn, name="Centre St and 16 Ave")
    # Words in the query's order rank first; S7 (Centre AV @ 16 ST) has them swapped.
    assert _ids(result) == ["S1", "S5", "S7"]
    s1 = result.stops[0]
    assert (s1.stop_code, s1.name, s1.routes) == ("4585", "SB Centre ST N @ 16 AV N", ["3"])
    assert result.stops[1].routes == []


@pytest.mark.parametrize(("query", "expected"), [("#4585", ["S1"]), ("6658", ["S5"])])
def test_by_stop_code(db_conn: psycopg.Connection, query: str, expected: list[str]) -> None:
    assert _ids(find_stops(db_conn, name=query)) == expected


def test_by_coordinates_nearest_first(db_conn: psycopg.Connection) -> None:
    result = find_stops(db_conn, lat=51.0675, lon=-114.0620, radius_m=100)
    assert _ids(result) == ["S1", "S5"]
    assert result.stops[0].distance_m == 0
    assert 0 < (result.stops[1].distance_m or 0) < 100


def test_name_and_coordinates_combined(db_conn: psycopg.Connection) -> None:
    result = find_stops(db_conn, lat=51.0675, lon=-114.0620, radius_m=5000, name="city hall")
    assert _ids(result) == ["S3"]
    assert result.stops[0].routes == ["201"]


def test_no_match_is_empty_not_error(db_conn: psycopg.Connection) -> None:
    assert find_stops(db_conn, name="Nowhere Blvd").stops == []


def test_needs_name_or_coordinates(db_conn: psycopg.Connection) -> None:
    with pytest.raises(ToolError, match="name or lat"):
        find_stops(db_conn)


def test_limit_is_capped(db_conn: psycopg.Connection) -> None:
    assert len(find_stops(db_conn, name="Centre", limit=1).stops) == 1
    assert len(find_stops(db_conn, name="Centre", limit=500).stops) == 5  # all Centre stops


def test_meta_reports_static_feed(db_conn: psycopg.Connection) -> None:
    meta = find_stops(db_conn, name="Centre").meta
    assert meta.data_as_of is not None
    assert meta.is_stale is False
    assert "Open Government Licence" in meta.attribution
