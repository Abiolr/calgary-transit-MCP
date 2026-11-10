"""Call every MCP tool in-process against the local database and print the JSON.

    PYTHONPATH=src uv run python -m scripts.try_tools

Goes through the MCP layer (argument validation, structured output, ToolError handling),
so it's what a client would see, minus the transport. Needs the worker to have run.
"""

import asyncio
import json

from mcp.server.mcpserver.exceptions import ToolError

from yyc_transit.db.pool import get_pool
from yyc_transit.server import mcp

CALLS: list[tuple[str, dict[str, object]]] = [
    ("find_stops", {"name": "Centre St and 16 Ave", "limit": 3}),
    ("find_stops", {"lat": 51.0447, "lon": -114.0719, "radius_m": 200, "limit": 3}),
    ("next_arrivals", {"stop_id": "6658", "limit": 3}),
    ("route_alerts", {"route": "MAX Orange"}),
    ("vehicles_on_route", {"route": "Red Line"}),
    ("route_reliability", {"route": "3", "window": "all_day"}),
    ("compare_routes", {"route_a": "1", "route_b": "MAX Teal"}),
    ("next_arrivals", {"stop_id": "nope"}),  # shows the error the model gets
]


def _shorten(value: object, max_items: int = 3) -> object:
    if isinstance(value, list):
        return [_shorten(v) for v in value[:max_items]] + (["…"] if len(value) > max_items else [])
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) > 160:
        return value[:160] + "…"
    return value


async def main() -> None:
    for name, args in CALLS:
        print(f"\n### {name}({json.dumps(args)})")
        try:
            result = await mcp.call_tool(name, args)
        except ToolError as exc:
            print(f"ToolError: {exc}")
            continue
        data = getattr(result, "structured_content", None)
        print(json.dumps(_shorten(data), indent=2, default=str))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        get_pool().close()
