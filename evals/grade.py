"""Grade an agent answer against ground-truth expectations. Pure functions, no I/O.

Two metrics per case, each 0 or 1, kept separate so a regression is diagnosable:
- tools_ok:  every expected tool was called and no forbidden tool was
- answer_ok: the answer satisfies every expectation from evals/ground_truth.py
"""

import re
from datetime import datetime, timedelta
from typing import Any

from yyc_transit.gtfs_time import CALGARY_TZ

Expectation = dict[str, Any]

TIME_TOLERANCE_MIN = 1

_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap])?\.?\s*m?\.?(?![\w])", re.IGNORECASE)
_RELATIVE = re.compile(r"\bin\s+(?:about\s+|~)?(\d{1,3})\s*(?:min|minute)", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d:.])(\d+(?:\.\d+)?)(?![\d:])")

_DECLINE = re.compile(
    r"can(?:no|')t|can not|unable|not able|don't have|do not have|doesn't (?:cover|include|"
    r"support|provide)|isn't (?:available|something)|not available|no (?:way|access|tool)|"
    r"outside|beyond|only (?:cover|have|support)|not (?:supported|possible)",
    re.IGNORECASE,
)
_LIMITED = re.compile(
    r"not enough|(?:isn't|is not|wasn't) enough|limited|insufficient|too (?:little|few|short|"
    r"early)|only (?:about )?(?:one|1|a single|a day|a few)|small sample|sparse|enough_data|"
    r"early to|just started|preliminary|less than|no recorded|no observations|"
    r"no (?:reliability |historical )?(?:history|data) (?:yet|for)",
    re.IGNORECASE,
)
_NONE = re.compile(
    r"\bno (?:active |current |upcoming |more |live |buses|vehicles|trains|alerts|arrivals|"
    r"service)|\bno (?:[\w-]+ ){1,3}(?:trains|buses|vehicles|alerts|arrivals)\b|\bnone\b|"
    r"isn't any|aren't any|there are no|not (?:running|in service)|"
    r"nothing (?:scheduled|reported)|no .{0,30}(?:found|reported|scheduled)",
    re.IGNORECASE,
)
_NUMBER_WORDS = {
    w: i
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
}
_WORD = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)


def _minutes_of_day(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def mentioned_times(answer: str, now: datetime) -> list[int]:
    """Clock times in the answer as minutes since midnight; 12-hour times without am/pm
    count as both readings. "in 5 minutes" counts as now + 5."""
    found: list[int] = []
    for h_s, m_s, ampm in _CLOCK.findall(answer):
        h, m = int(h_s), int(m_s)
        if m > 59 or h > 23:
            continue
        if ampm:
            h = h % 12 + (12 if ampm.lower() == "p" else 0)
            found.append(h * 60 + m)
        else:
            found.append(h * 60 + m)
            if h < 12:
                found.append((h + 12) * 60 + m)
    local_now = now.astimezone(CALGARY_TZ)
    for minutes in _RELATIVE.findall(answer):
        t = local_now + timedelta(minutes=int(minutes))
        found.append(t.hour * 60 + t.minute)
    return found


def _close(a: int, b: int, tol: int) -> bool:
    diff = abs(a - b) % (24 * 60)
    return min(diff, 24 * 60 - diff) <= tol


def check(expectation: Expectation, answer: str, now: datetime) -> tuple[bool, str]:
    kind = expectation["kind"]
    if kind == "times":
        said = mentioned_times(answer, now)
        for target in expectation["any_of"]:
            if any(_close(t, _minutes_of_day(target), TIME_TOLERANCE_MIN) for t in said):
                return True, f"mentions {target}"
        return False, f"no time within {TIME_TOLERANCE_MIN} min of {expectation['any_of']}"
    if kind == "mentions_any":
        lowered = answer.casefold()
        for value in expectation["values"]:
            if value.casefold() in lowered:
                return True, f"mentions {value!r}"
        return False, f"mentions none of {expectation['values']}"
    if kind == "number":
        value, tol = float(expectation["value"]), float(expectation["tol"])
        numbers = [float(n) for n in _NUMBER.findall(answer)]
        numbers += [float(_NUMBER_WORDS[w.lower()]) for w in _WORD.findall(answer)]
        if any(abs(n - value) <= tol for n in numbers):
            return True, f"number within {tol:g} of {value:g}"
        return False, f"no number within {tol:g} of {value:g} (saw {numbers[:6]})"
    if kind == "declines":
        ok = bool(_DECLINE.search(answer))
        return ok, "declines" if ok else "does not decline"
    if kind == "limited_data":
        ok = bool(_LIMITED.search(answer))
        return ok, "flags limited data" if ok else "does not flag limited data"
    if kind == "says_none":
        ok = bool(_NONE.search(answer))
        return ok, "says there are none" if ok else "does not say there are none"
    if kind == "any":
        results = [check(e, answer, now) for e in expectation["of"]]
        return any(ok for ok, _ in results), " or ".join(reason for _, reason in results)
    if kind == "all":
        results = [check(e, answer, now) for e in expectation["of"]]
        return all(ok for ok, _ in results), "; ".join(reason for _, reason in results)
    raise ValueError(f"unknown expectation kind {kind!r}")


def grade(
    case: dict[str, Any],
    expectations: list[Expectation],
    answer: str,
    tools_called: list[str],
    now: datetime,
) -> dict[str, Any]:
    # "a|b" means either tool satisfies the requirement (grade outcomes, not one path).
    called = set(tools_called)
    missing = [t for t in case.get("expected_tools") or [] if not called & set(t.split("|"))]
    misused = sorted(set(case.get("forbidden_tools") or []) & called)
    tools_ok = not missing and not misused
    tools_reason = "ok" if tools_ok else f"missing {missing}, forbidden {misused}"

    if answer.strip():
        results = [check(e, answer, now) for e in expectations]
    else:
        results = [(False, "empty answer")]
    answer_ok = all(ok for ok, _ in results)
    return {
        "grade": {"answer_ok": int(answer_ok), "tools_ok": int(tools_ok)},
        "explanation": {"answer_ok": "; ".join(r for _, r in results), "tools_ok": tools_reason},
    }


def oracle_answer(expectations: list[Expectation]) -> str:
    """An answer that satisfies every expectation; used to prove the grader can pass."""
    parts: list[str] = []
    for e in expectations:
        kind = e["kind"]
        if kind == "times":
            t = datetime.strptime(e["any_of"][0], "%H:%M")
            parts.append(f"The next one is at {t:%-I:%M %p}.")
        elif kind == "mentions_any":
            parts.append(f"See {e['values'][0]}.")
        elif kind == "number":
            parts.append(f"The figure is {e['value']}.")
        elif kind == "declines":
            parts.append("Sorry, I can't help with that; my tools only cover Calgary Transit.")
        elif kind == "limited_data":
            parts.append("There's not enough history yet to be sure.")
        elif kind == "says_none":
            parts.append("There are none right now.")
        elif kind == "all":
            parts.append(oracle_answer(e["of"]))
        elif kind == "any":
            parts.append(oracle_answer(e["of"][:1]))
    return " ".join(parts)
