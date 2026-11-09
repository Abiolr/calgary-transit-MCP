# yyc-transit-mcp

An [MCP](https://modelcontextprotocol.io) server that lets AI assistants answer
"when's my bus, and can I trust it?" using live Calgary Transit data.

> **Status:** scaffold. See [PLAN.md](PLAN.md) for the build plan.

## Tools

| Tool | Description |
|---|---|
| `find_stops` | Stops near a location or matching a name |
| `next_arrivals` | Next arrivals at a stop, with live delays |
| `route_alerts` | Active service alerts for a route or stop |
| `vehicles_on_route` | Live vehicle positions on a route |
| `route_reliability` | Historical on-time % for a route and time window |
| `compare_routes` | Reliability for two routes side by side |

## Quick start

```bash
cp .env.example .env
uv sync --all-extras
docker compose up -d db
uv run alembic upgrade head
uv run yyc-transit-worker   # ingest schedule + start polling live feeds
uv run yyc-transit-mcp      # MCP server over stdio
```

### Use with Claude Desktop / Claude Code

```json
{
  "mcpServers": {
    "yyc-transit": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/yyc-transit-mcp", "yyc-transit-mcp"]
    }
  }
}
```

## Architecture

```
static GTFS zip ──nightly──▶ ingest ──▶ Postgres + PostGIS ◀── MCP server (MCPServer)
GTFS-RT feeds   ──every 30s─▶ poller ──▶ live state + delay history     │
                                                                         ▼
                                                              agent + eval harness
```

## Evals

_TODO: tool-selection accuracy, answer correctness, latency, before/after numbers._

## Data & attribution

Contains information licensed under the Open Government Licence – City of Calgary.
