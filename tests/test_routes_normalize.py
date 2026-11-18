"""Pure matching helpers: how users name routes and stops vs how Calgary writes them."""

import re

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from yyc_transit.tools.routes import RouteRef, match_route, route_label
from yyc_transit.tools.stops import ranking_pattern, stop_name_patterns

ROUTES = [
    RouteRef("3-20800", "3", "Sandstone/Elbow Drive"),
    RouteRef("300-20800", "300", "BRT Airport/City Centre"),
    RouteRef("201-20800", "201", "Red Line - Somerset - Bridlewood/Tuscany CTrain"),
    RouteRef("202-20800", "202", "Blue Line - Saddletowne/69 Street CTrain"),
    RouteRef("306-20800", "MT", "MAX Teal Westbrook/Douglas Glen"),
    RouteRef("303-20800", "MO", "MAX Orange Brentwood/Saddletowne"),
]


@pytest.mark.parametrize(
    ("text", "short_name"),
    [
        ("3", "3"),
        ("route 3", "3"),
        ("Route #3", "3"),
        ("the 3", "3"),
        ("mt", "MT"),
        ("MAX Teal", "MT"),
        ("teal", "MT"),
        ("306", "MT"),  # the RT feed's spelling
        ("Red Line", "201"),
        ("red", "201"),
        ("201", "201"),
        # Tools show routes as labels; the model may pass one straight back.
        ("Red Line (201)", "201"),
        ("MAX Teal (MT)", "MT"),
    ],
)
def test_match_route(text: str, short_name: str) -> None:
    assert match_route(text, ROUTES).short_name == short_name


def test_short_name_wins_over_substring() -> None:
    # "3" must not be ambiguous with 300/303/306 or names containing "3".
    assert match_route("3", ROUTES).route_id == "3-20800"


def test_ambiguous_route_names_candidates() -> None:
    with pytest.raises(ToolError, match=r"201.*202"):
        match_route("line", ROUTES)


def test_unknown_route() -> None:
    with pytest.raises(ToolError, match="No route matches 'purple'"):
        match_route("purple", ROUTES)


def _matches(query: str, name: str) -> bool:
    # Postgres \m / \M are word start / end; Python's \b covers both for this check.
    patterns = [p.replace(r"\m", r"\b").replace(r"\M", r"\b") for p in stop_name_patterns(query)]
    return all(re.search(p, name, re.IGNORECASE) for p in patterns)


@pytest.mark.parametrize(
    "query",
    [
        "Centre St and 16 Ave",
        "centre street & 16th avenue",
        "Centre St N at 16 Av N",
        "16 ave centre",
        "cent 16",
    ],
)
def test_stop_name_matches_calgary_style(query: str) -> None:
    assert _matches(query, "SB Centre ST N @ 16 AV N")


def test_number_matches_whole_word_only() -> None:
    assert not _matches("Centre St and 16 Ave", "NB Centre ST N @ 116 AV N")
    assert not _matches("16 ave", "SB Centre ST N @ 160 AV N")


def test_abbreviation_is_whole_word() -> None:
    # "st" (street) must not match the start of "Station".
    assert not _matches("city hall st", "City Hall LRT Station")
    assert _matches("city hall station", "City Hall LRT Station (NB Macleod TR @ 7 AV SE)")


def test_station_is_optional() -> None:
    # Calgary's CTrain platforms are often named without "station".
    assert _matches("city hall station", "WB City Hall/Bow Valley College (Free Fare Zone)")
    assert _matches("brentwood lrt station", "Brentwood LRT Station")


def test_empty_query_has_no_patterns() -> None:
    assert stop_name_patterns(" & at ") == []


def test_ordered_pattern_prefers_query_word_order() -> None:
    pattern = ranking_pattern("Centre St and 16 Ave")
    as_python = pattern.replace(r"\m", r"\b").replace(r"\M", r"\b")
    assert re.search(as_python, "SB Centre ST N @ 16 AV N", re.IGNORECASE)
    assert not re.search(as_python, "EB Centre AV @ 16 ST E", re.IGNORECASE)


LRT, BUS = 0, 3


@pytest.mark.parametrize(
    ("short", "long", "route_type", "label"),
    [
        # Riders say "Red Line" and "MAX Teal", not 201 and MT; the code stays for the tools.
        ("201", "Red Line - Somerset - Bridlewood/Tuscany CTrain", LRT, "Red Line (201)"),
        ("202", "Blue Line - Saddletowne/69 Street CTrain", LRT, "Blue Line (202)"),
        ("MT", "MAX Teal Westbrook/Douglas Glen", BUS, "MAX Teal (MT)"),
        ("MO", "MAX Orange Brentwood/Saddletowne", BUS, "MAX Orange (MO)"),
        ("201", "Red Line", LRT, "Red Line (201)"),
        # Numbered buses keep their number: their long names aren't what riders say.
        ("3", "Sandstone/Elbow Drive", BUS, "3"),
        ("300", "BRT Airport/City Centre", BUS, "300"),
        # No usable long name: fall back to the code.
        ("MT", "", BUS, "MT"),
        ("201", None, LRT, "201"),
    ],
)
def test_route_label(short: str, long: str | None, route_type: int, label: str) -> None:
    assert route_label(short, long, route_type) == label


def test_train_counts_as_a_station_word() -> None:
    # "next train at City Hall": "train" must not be a required word (no stop name has it).
    assert _matches("city hall train", "WB City Hall/Bow Valley College (Free Fare Zone)")
