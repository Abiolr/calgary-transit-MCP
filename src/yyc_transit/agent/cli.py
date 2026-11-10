"""`yyc-transit-agent "question"`: ask Claude a Calgary Transit question through the MCP tools.

Needs the `agent` extra (`pip install "yyc-transit-mcp[agent]"`) and ANTHROPIC_API_KEY.
Uses DATABASE_URL and the real clock. --snapshot (developers, from a repo checkout) uses
the frozen eval snapshot in evals/snapshot.json, so answers match what the evals grade.
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime

from yyc_transit.config import get_settings

try:
    from yyc_transit.agent.agent import repo_checkout, run_agent
except ImportError as exc:  # the anthropic SDK is an optional extra
    raise SystemExit(
        f'yyc-transit-agent needs the agent extra: pip install "yyc-transit-mcp[agent]" ({exc})'
    ) from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask about Calgary Transit")
    parser.add_argument("question", nargs="+")
    parser.add_argument("--model", default=get_settings().agent_model)
    parser.add_argument(
        "--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"]
    )
    parser.add_argument("--snapshot", action="store_true", help="use the frozen eval snapshot")
    parser.add_argument("--trace", action="store_true", help="print every tool call and result")
    args = parser.parse_args()

    now = None
    server_env = None
    if args.snapshot:
        root = repo_checkout()
        snapshot = root / "evals" / "snapshot.json" if root else None
        if snapshot is None or not snapshot.exists():
            parser.error("--snapshot needs a repo checkout with evals/snapshot.json")
        snap = json.loads(snapshot.read_text())
        now = datetime.fromisoformat(snap["snapshot_at"])
        server_env = {"DATABASE_URL": snap["database_url"], "YYC_TRANSIT_NOW": snap["snapshot_at"]}

    result = asyncio.run(
        run_agent(
            " ".join(args.question),
            model=args.model,
            effort=args.effort,
            now=now,
            server_env=server_env,
        )
    )
    if args.trace:
        for turn in result.trace[2:]:
            label = turn["role"] + (f" {turn['name']}" if "name" in turn else "")
            print(f"--- {label}\n{turn['content']}\n", file=sys.stderr)
    print(result.answer or f"(no answer: stopped with {result.stop_reason})")
    tools = ", ".join(c.name + ("!" if c.is_error else "") for c in result.tool_calls) or "none"
    print(
        f"\n[{result.model} · tools: {tools} · {result.turns} turns · "
        f"{result.usage['input_tokens']} in / {result.usage['output_tokens']} out tokens · "
        f"{result.latency_s:.1f}s]",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
