"""`yyc-transit-agent "question"`: ask Claude a Calgary Transit question through the MCP tools.

Uses the live database and the real clock by default; --snapshot uses the frozen eval
snapshot (evals/snapshot.json) instead, so answers match what the evals grade against.
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime

from yyc_transit.agent.agent import REPO_ROOT, run_agent
from yyc_transit.config import get_settings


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
        snap = json.loads((REPO_ROOT / "evals" / "snapshot.json").read_text())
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
