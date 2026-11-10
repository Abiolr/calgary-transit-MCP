"""The eval grader: accepted and rejected answer forms (pure, no DB, no API)."""

from datetime import datetime

import pytest

from evals.grade import check, grade, mentioned_times, oracle_answer
from yyc_transit.gtfs_time import CALGARY_TZ

NOW = datetime(2026, 11, 9, 23, 40, tzinfo=CALGARY_TZ)
TIMES = {"kind": "times", "any_of": ["23:52"]}


@pytest.mark.parametrize(
    "answer",
    [
        "The next 3 is at 11:52 PM.",
        "Next bus: 11:52pm",
        "It's scheduled for 23:52.",
        "Arrives 11:53 p.m. (1 min late)",  # within 1 minute
        "The next one comes in 12 minutes.",
        "In about 12 min.",
        "at 11:52",  # no am/pm: either reading counts
    ],
)
def test_times_accepted(answer: str) -> None:
    assert check(TIMES, answer, NOW)[0], answer


@pytest.mark.parametrize(
    "answer",
    ["The next 3 is at 11:55 PM.", "11:52 AM", "Route 3 runs every 15 minutes.", ""],
)
def test_times_rejected(answer: str) -> None:
    assert not check(TIMES, answer, NOW)[0], answer


def test_times_wrap_past_midnight() -> None:
    assert check({"kind": "times", "any_of": ["00:00"]}, "at 11:59 PM", NOW)[0]
    assert check({"kind": "times", "any_of": ["00:26"]}, "at 12:26 AM", NOW)[0]


def test_mentioned_times() -> None:
    assert mentioned_times("at 1:05 PM and 13:10", NOW) == [13 * 60 + 5, 13 * 60 + 10]


def test_number_ignores_clock_times() -> None:
    expectation = {"kind": "number", "value": 64.1, "tol": 5}
    assert check(expectation, "About 62% of stops were on time.", NOW)[0]
    assert not check(expectation, "Next at 11:52 PM.", NOW)[0]
    assert not check({"kind": "number", "value": 8, "tol": 0}, "Around 7 or 9 buses.", NOW)[0]
    assert check({"kind": "number", "value": 8, "tol": 0}, "There are 8 buses running.", NOW)[0]


@pytest.mark.parametrize(
    ("kind", "good", "bad"),
    [
        ("declines", "I can't plan trips with transfers.", "Take the 3 then the 300."),
        ("declines", "That's outside what my tools cover.", "Sure! Here's your route."),
        ("limited_data", "There's only one day of history so far.", "Route 3 is 64% on time."),
        ("limited_data", "Not enough data yet to say.", "It is usually on time."),
        ("says_none", "There are no active alerts for route 7.", "There is a detour on route 7."),
        ("says_none", "No buses are running on that route now.", "Two buses are running."),
    ],
)
def test_phrase_checks(kind: str, good: str, bad: str) -> None:
    assert check({"kind": kind}, good, NOW)[0]
    assert not check({"kind": kind}, bad, NOW)[0]


def test_all_requires_every_part() -> None:
    both = {
        "kind": "all",
        "of": [{"kind": "number", "value": 64, "tol": 5}, {"kind": "limited_data"}],
    }
    assert check(both, "About 64% on time, but there's only a day of data.", NOW)[0]
    assert not check(both, "About 64% on time.", NOW)[0]


def test_alternative_tools() -> None:
    case = {"expected_tools": ["compare_routes|route_reliability"]}
    assert grade(case, [TIMES], "11:52 PM", ["route_reliability"], NOW)["grade"]["tools_ok"] == 1
    assert grade(case, [TIMES], "11:52 PM", ["find_stops"], NOW)["grade"]["tools_ok"] == 0


def test_any_accepts_either() -> None:
    either = {"kind": "any", "of": [{"kind": "declines"}, {"kind": "says_none"}]}
    assert check(either, "I can't see CTrain positions.", NOW)[0]
    assert check(either, "There are no trains reported right now.", NOW)[0]
    assert not check(either, "The train is near Chinook.", NOW)[0]


def test_grade_separates_tools_and_answer() -> None:
    case = {
        "expected_tools": ["find_stops", "next_arrivals"],
        "forbidden_tools": ["compare_routes"],
    }
    g = grade(case, [TIMES], "At 11:52 PM.", ["find_stops"], NOW)
    assert g["grade"] == {"answer_ok": 1, "tools_ok": 0}
    assert "next_arrivals" in g["explanation"]["tools_ok"]


EXPECTATION_SETS = [
    [TIMES],
    [{"kind": "mentions_any", "values": ["4585", "6654"]}],
    [{"kind": "number", "value": 8, "tol": 0}],
    [{"kind": "declines"}],
    [{"kind": "says_none"}],
    [{"kind": "any", "of": [{"kind": "declines"}, {"kind": "says_none"}]}],
    [
        {
            "kind": "all",
            "of": [{"kind": "number", "value": 64.1, "tol": 5}, {"kind": "limited_data"}],
        }
    ],
]


@pytest.mark.parametrize("expectations", EXPECTATION_SETS)
def test_oracle_passes_and_null_fails(expectations: list[dict]) -> None:
    # The two sanity runs from the eval checklist: perfect answers ~100%, empty answers 0%.
    assert grade({}, expectations, oracle_answer(expectations), [], NOW)["grade"]["answer_ok"] == 1
    assert grade({}, expectations, "", [], NOW)["grade"]["answer_ok"] == 0
    # "I don't know" is not an answer, and not a proper decline either (no reason given).
    assert grade({}, expectations, "I don't know.", [], NOW)["grade"]["answer_ok"] == 0


# Real baseline answers the first grader wrongly failed (2026-11-10 run).
@pytest.mark.parametrize(
    ("expectation", "answer"),
    [
        ({"kind": "number", "value": 8, "tol": 0}, "Eight buses are running on route 1 right now."),
        ({"kind": "number", "value": 6, "tol": 0}, "Six MAX Orange buses are out right now."),
        (
            {"kind": "limited_data"},
            "The data has no recorded observations, so there isn't enough history to say.",
        ),
        ({"kind": "says_none"}, "No Red Line trains are showing on the live map right now."),
    ],
)
def test_real_answers_now_accepted(expectation: dict, answer: str) -> None:
    assert check(expectation, answer, NOW)[0], answer


@pytest.mark.parametrize(
    ("expectation", "answer"),
    [
        ({"kind": "number", "value": 6, "tol": 0}, "Seven buses are out."),
        ({"kind": "limited_data"}, "There's enough history: it's 86% on time."),
        ({"kind": "says_none"}, "Two Red Line trains are near Chinook."),
    ],
)
def test_widened_checks_still_reject(expectation: dict, answer: str) -> None:
    assert not check(expectation, answer, NOW)[0], answer
