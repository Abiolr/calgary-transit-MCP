"""Eval runner for the transit agent.

    PYTHONPATH=src uv run python -m evals.run --review          # no API calls
    PYTHONPATH=src uv run python -m evals.run --only arrivals-01 --reps 1
    PYTHONPATH=src uv run python -m evals.run                   # full run, 3 reps

--review renders every case with its ground truth into evals/questions.md and runs the
two sanity checks (oracle answers must score ~100%, empty answers 0%). Nothing is paid.

A run writes to .claude/hillclimb/transit-agent/<variant>/:
  results.jsonl        one row per (case, rep), written as each finishes; resumable
  traces/<id>_rep<k>.json   the full conversation, tool calls and results included
  errors.jsonl         attempts that never produced a gradable answer (API error, timeout,
                       wrong model served); never scored as model failures

The measuring instrument (this runner, the grader, ground truth, the cases) is hashed;
after any change the run refuses to start until you pass --approve-harness yourself.
The agent and tool descriptions are deliberately NOT hashed: they're what gets tuned.
"""

import argparse
import asyncio
import hashlib
import json
import math
import random
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic
import psycopg
import yaml

from evals.grade import grade, oracle_answer
from evals.ground_truth import resolve
from yyc_transit.agent.agent import run_agent
from yyc_transit.config import get_settings
from yyc_transit.gtfs_time import CALGARY_TZ

EVALS = Path(__file__).parent
REPO = EVALS.parent
FLOW = REPO / ".claude" / "hillclimb" / "transit-agent"
HARNESS_FILES = [
    EVALS / "run.py",
    EVALS / "grade.py",
    EVALS / "ground_truth.py",
    EVALS / "questions.yaml",
]
METRICS = [
    {"id": "answer_ok", "label": "Answer", "kind": "binary"},
    {"id": "tools_ok", "label": "Tools", "kind": "binary"},
]
API_RETRIES = 3  # on top of the SDK's own retries


def load_snapshot() -> tuple[str, datetime]:
    snap = json.loads((EVALS / "snapshot.json").read_text())
    return snap["database_url"], datetime.fromisoformat(snap["snapshot_at"])


def load_cases(only: set[str] | None) -> list[dict[str, Any]]:
    cases = yaml.safe_load((EVALS / "questions.yaml").read_text())
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate case ids in questions.yaml")
    if only:
        unknown = only - set(ids)
        if unknown:
            raise SystemExit(f"unknown case ids: {sorted(unknown)}")
        cases = [c for c in cases if c["id"] in only]
    return cases


def resolve_all(cases: list[dict[str, Any]], db_url: str, now: datetime) -> dict[str, list[dict]]:
    with psycopg.connect(db_url) as conn:
        return {c["id"]: [resolve(conn, now, chk) for chk in c["checks"]] for c in cases}


def wilson95(values: list[int]) -> tuple[float, float, float]:
    """Pass rate with a 95% Wilson interval: honest at small n and at 0% / 100%, where the
    normal approximation collapses to a zero-width interval."""
    n = len(values)
    if n == 0:
        return 0.0, 0.0, 0.0
    p, z = sum(values) / n, 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return p, max(0.0, centre - half), min(1.0, centre + half)


# --- Review: no API calls ------------------------------------------------------------


def review(cases: list[dict[str, Any]], expectations: dict[str, list[dict]], now: datetime) -> None:
    lines = [
        "# Eval cases",
        "",
        f"Snapshot: {now.isoformat()} "
        f"(Calgary {now.astimezone(CALGARY_TZ):%a %-I:%M %p}). "
        "Ground truth below is computed from that snapshot. Regenerate with "
        "`python -m evals.run --review`.",
        "",
        "| id | tags | expected tools | ground truth |",
        "|---|---|---|---|",
    ]
    for c in cases:
        truth = "; ".join(_describe(e) for e in expectations[c["id"]])
        tools = ", ".join(c.get("expected_tools") or []) or "(none)"
        lines.append(f"| {c['id']} | {', '.join(c['tags'])} | {tools} | {truth} |")
    lines.append("")
    for c in cases:
        lines += [f"## {c['id']}", "", "````text", c["question"], "````", ""]
    (EVALS / "questions.md").write_text("\n".join(lines))

    oracle = [
        grade(c, expectations[c["id"]], oracle_answer(expectations[c["id"]]), [], now)
        for c in cases
    ]
    null = [grade(c, expectations[c["id"]], "", [], now) for c in cases]
    o = sum(g["grade"]["answer_ok"] for g in oracle)
    n = sum(g["grade"]["answer_ok"] for g in null)
    print(f"wrote evals/questions.md ({len(cases)} cases)")
    print(f"oracle answers: {o}/{len(cases)} pass   (must be all)")
    print(f"empty answers:  {n}/{len(cases)} pass   (must be none)")
    for c, g in zip(cases, oracle, strict=True):
        if not g["grade"]["answer_ok"]:
            print(f"  oracle FAILED {c['id']}: {g['explanation']['answer_ok']}")


def _describe(e: dict[str, Any]) -> str:
    kind = e["kind"]
    if kind == "times":
        return "time within 1 min of " + " or ".join(e["any_of"][:6])
    if kind == "mentions_any":
        values = e["values"]
        more = f" (+{len(values) - 8} more)" if len(values) > 8 else ""
        return "mentions any of " + ", ".join(f"`{v}`" for v in values[:8]) + more
    if kind == "number":
        return f"number {e['value']:g} ± {e['tol']:g}"
    if kind in ("all", "any"):
        joiner = " AND " if kind == "all" else " OR "
        return "(" + joiner.join(_describe(x) for x in e["of"]) + ")"
    return {
        "declines": "declines (says it can't help)",
        "limited_data": "flags limited data",
        "says_none": "says there are none",
    }[kind]


# --- Harness gate -------------------------------------------------------------------


def harness_sha() -> str:
    digest = hashlib.sha256()
    for path in HARNESS_FILES:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _harness_approved() -> bool:
    state_path = FLOW / "_state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    return state.get("harness_sha") == harness_sha()


def check_harness(approve: bool) -> None:
    state_path = FLOW / "_state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    sha = harness_sha()
    if state.get("harness_sha") != sha and not approve:
        print(
            "The eval harness (runner, grader, ground truth or cases) changed since it was "
            "last approved.\nReview the change, then re-run with --approve-harness.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    state.update(
        harness_sha=sha,
        metrics=METRICS,
        harness_paths=[str(p.relative_to(REPO)) for p in HARNESS_FILES],
    )
    FLOW.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n")


# --- Run ----------------------------------------------------------------------------


def _done(variant_dir: Path) -> set[tuple[str, int]]:
    path = variant_dir / "results.jsonl"
    if not path.exists():
        return set()
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {(r["prompt_id"], r["rep"]) for r in rows}


def _append(path: Path, row: dict[str, Any]) -> None:
    with path.open("a") as f:
        f.write(json.dumps(row, default=str) + "\n")


async def run_case(
    case: dict[str, Any],
    rep: int,
    *,
    expectations: list[dict],
    args: argparse.Namespace,
    db_url: str,
    now: datetime,
    variant_dir: Path,
    gate: asyncio.Semaphore,
) -> None:
    env = {"DATABASE_URL": db_url, "YYC_TRANSIT_NOW": now.isoformat()}
    error: dict[str, Any] | None = None
    async with gate:
        for attempt in range(1, API_RETRIES + 1):
            try:
                result = await asyncio.wait_for(
                    run_agent(
                        case["question"],
                        model=args.model,
                        effort=args.effort,
                        now=now,
                        server_env=env,
                    ),
                    timeout=args.timeout_s,
                )
            except TimeoutError:
                error = {"failure": "timeout", "attempt": attempt}
                break  # a hung case reclaims its slot; don't retry into another hang
            except (
                anthropic.RateLimitError,
                anthropic.InternalServerError,
                anthropic.APIConnectionError,
            ) as exc:
                error = {"failure": "serving_error", "attempt": attempt, "detail": str(exc)[:300]}
                await asyncio.sleep(min(30, 2**attempt) + random.random())
                continue
            except Exception as exc:
                error = {"failure": "harness_error", "attempt": attempt, "detail": repr(exc)[:300]}
                break
            if not (result.model or "").startswith(args.model):
                error = {"failure": "model_mismatch", "attempt": attempt, "served": result.model}
                break
            g = grade(case, expectations, result.answer, [c.name for c in result.tool_calls], now)
            traces = variant_dir / "traces"
            traces.mkdir(parents=True, exist_ok=True)
            (traces / f"{case['id']}_rep{rep}.json").write_text(json.dumps(result.trace, indent=2))
            _append(
                variant_dir / "results.jsonl",
                {
                    "prompt_id": case["id"],
                    "prompt": case["question"],
                    "tags": case["tags"],
                    "rep": rep,
                    "model": result.model,
                    "stop_reason": result.stop_reason,
                    "status": "truncated" if result.stop_reason == "max_tokens" else "ok",
                    **g,
                    "expected": expectations,
                    "answer": result.answer,
                    "tools_called": [c.name for c in result.tool_calls],
                    "tool_errors": sum(c.is_error for c in result.tool_calls),
                    "tool_calls": len(result.tool_calls),
                    "turns": result.turns,
                    "latency_s": round(result.latency_s, 2),
                    "usage": result.usage,
                    "meta": {"attempts": attempt, "effort": args.effort},
                },
            )
            mark = "✓" if g["grade"]["answer_ok"] else "✗"
            print(f"{mark} {case['id']} rep{rep}  {g['explanation']['answer_ok'][:90]}")
            return
    assert error is not None
    _append(
        variant_dir / "errors.jsonl",
        {"prompt_id": case["id"], "rep": rep, "model": args.model, **error},
    )
    print(f"! {case['id']} rep{rep}  {error['failure']}")


def regrade(
    variant_dir: Path,
    cases: list[dict[str, Any]],
    expectations: dict[str, list[dict]],
    now: datetime,
    write: bool,
) -> None:
    """Re-score saved answers with the current grader (no API calls). Rows whose question
    text changed are dropped instead, so the next run re-asks them."""
    path = variant_dir / "results.jsonl"
    by_id = {c["id"]: c for c in cases}
    kept, changed, dropped = [], 0, []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        case = by_id.get(row["prompt_id"])
        if case is None or case["question"] != row["prompt"]:
            dropped.append(f"{row['prompt_id']} rep{row['rep']}")
            continue
        new = grade(case, expectations[case["id"]], row["answer"], row["tools_called"], now)
        if new["grade"] != row["grade"]:
            changed += 1
            print(f"  {row['prompt_id']} rep{row['rep']}: {row['grade']} -> {new['grade']}")
        row.update(new, expected=expectations[case["id"]])
        kept.append(row)
    print(f"{changed} grades change, {len(dropped)} rows dropped (question changed): {dropped}")
    if not write:
        print("dry run: approve the grader change with --approve-harness to write it")
        return
    path.write_text("".join(json.dumps(r, default=str) + "\n" for r in kept))
    summarize(variant_dir)


def summarize(variant_dir: Path) -> None:
    path = variant_dir / "results.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    ok = [r for r in rows if r["status"] == "ok"]
    errors_path = variant_dir / "errors.jsonl"
    n_errors = len(errors_path.read_text().splitlines()) if errors_path.exists() else 0
    print(
        f"\n{variant_dir.name}: {len(rows)} graded rows "
        f"({len(rows) - len(ok)} truncated), {n_errors} errors"
    )
    for m in ("answer_ok", "tools_ok"):
        p, lo, hi = wilson95([r["grade"][m] for r in ok])
        print(f"  {m:<10} {p:6.1%}  (95% CI {lo:.0%}-{hi:.0%})")
    by_tag: dict[str, list[int]] = defaultdict(list)
    for r in ok:
        by_tag[r["tags"][0]].append(r["grade"]["answer_ok"])
    print(
        "  answer_ok by category: " + ", ".join(f"{t} {sum(v)}/{len(v)}" for t, v in by_tag.items())
    )
    lat = sorted(r["latency_s"] for r in ok)
    if lat:
        tokens_in = sum(r["usage"]["input_tokens"] for r in ok)
        tokens_out = sum(r["usage"]["output_tokens"] for r in ok)
        print(
            f"  latency p50 {lat[len(lat) // 2]:.1f}s  p95 {lat[int(len(lat) * 0.95)]:.1f}s · "
            f"tool calls/case {sum(r['tool_calls'] for r in ok) / len(ok):.1f} · "
            f"tokens {tokens_in:,} in / {tokens_out:,} out"
        )


async def run(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    expectations: dict[str, list[dict]],
    db_url: str,
    now: datetime,
) -> None:
    variant_dir = FLOW / args.variant
    variant_dir.mkdir(parents=True, exist_ok=True)
    done = _done(variant_dir)
    todo = [(c, rep) for c in cases for rep in range(args.reps) if (c["id"], rep) not in done]
    print(
        f"{len(todo)} attempts to run ({len(done)} already done) "
        f"on {args.model}, effort {args.effort}"
    )
    gate = asyncio.Semaphore(args.concurrency)
    started = time.perf_counter()
    await asyncio.gather(
        *(
            run_case(
                c,
                rep,
                expectations=expectations[c["id"]],
                args=args,
                db_url=db_url,
                now=now,
                variant_dir=variant_dir,
                gate=gate,
            )
            for c, rep in todo
        )
    )
    print(f"wall clock {time.perf_counter() - started:.0f}s")
    summarize(variant_dir)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the transit agent evals")
    parser.add_argument(
        "--review", action="store_true", help="render cases + sanity checks; no API"
    )
    parser.add_argument("--variant", default="baseline", help="baseline or v1, v2, ...")
    parser.add_argument("--model", default=get_settings().agent_model)
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--timeout-s", type=float, default=120)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--approve-harness", action="store_true")
    parser.add_argument(
        "--regrade", action="store_true", help="re-score saved answers with the current grader"
    )
    args = parser.parse_args()
    if args.variant != "baseline" and not (args.variant[:1] == "v" and args.variant[1:].isdigit()):
        raise SystemExit(
            "--variant must be 'baseline' or v1, v2, ... (the report ignores other names)"
        )

    db_url, now = load_snapshot()
    cases = load_cases(set(args.only.split(",")) if args.only else None)
    expectations = resolve_all(cases, db_url, now)
    if args.review:
        review(cases, expectations, now)
        return
    if args.regrade:
        approved = args.approve_harness or _harness_approved()
        if approved:
            check_harness(approve=True)
        regrade(FLOW / args.variant, cases, expectations, now, write=approved)
        return
    check_harness(args.approve_harness)
    asyncio.run(run(args, cases, expectations, db_url, now))


if __name__ == "__main__":
    main()
