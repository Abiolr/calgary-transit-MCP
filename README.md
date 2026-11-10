# yyc-transit-mcp

An [MCP](https://modelcontextprotocol.io) server that lets AI assistants answer
"when's my bus, and can I trust it?" using live Calgary Transit data.

> **Status:** scaffold. See [PLAN.md](PLAN.md) for the build plan.

## Tools

| Tool | Description |
|---|---|
| `find_stops` | Stops by name ("Centre St and 16 Ave"), stop number ("#4585") or location, with the routes serving each |
| `next_arrivals` | Next arrivals at a stop in the next 3 h: live, scheduled or cancelled |
| `route_alerts` | Active detours, closures and delays for a route or stop |
| `vehicles_on_route` | Live bus positions on a route, with headsign and delay |
| `route_reliability` | Historical on-time % (1 min early to 5 min late), median and p90 delay, by time of day |
| `compare_routes` | Reliability for two routes side by side |

Routes can be named the way riders say them: "3", "route 3", "MAX Teal", "Red Line".
Every response carries `meta.data_as_of`, `meta.is_stale` and the licence attribution; live
predictions are withheld when the feed is stale. Times are Calgary local time.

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

## Static ingest

```bash
uv run yyc-transit-ingest --download            # fetch the City feed and load it
uv run yyc-transit-ingest --source path/to/gtfs  # a zip or a directory
```

The whole load is one transaction (readers see the old feed until commit), and an
unchanged feed is detected by SHA-256 and skipped.

Measured 2026-11-09 on an M-series MacBook, Postgres 16 + PostGIS 3.4 in Docker:

| | |
|---|---|
| Download (10 MB zip, 62 MB unzipped) | 1.5 s |
| Load (COPY + indexes, one transaction) | **5.4 s** |
| stop_times | 927,070 |
| trips | 27,634 |
| stops | 6,213 |
| routes | 261 |
| service dates | 2026-10-13 to 2026-12-20 |

## Realtime ingest

The worker polls the three GTFS-RT feeds every 30 s. Live state (`rt_*` tables) is replaced
in one transaction per poll; **delay history** (`stop_delays`) keeps one row per stop visit,
written when the vehicle reaches the stop and refined by later polls.

Calgary's feed needs real cleanup; trip updates carry no `delay`, and after 18:00 most
predictions are stamped a day ahead (UTC date bug). See `tests/fixtures/rt/README.md`.

One poll, measured 2026-11-09 ~23:00 local:

| | |
|---|---|
| Poll duration (3 downloads + DB writes) | 1.7–9.4 s |
| Live predictions | ~18,000 |
| Predictions corrected for the +24 h bug | ~5,000 |
| Stop visits written to history | ~350 per poll |
| Trip ids not in the static feed | 4 |

```bash
docker compose up -d --build worker     # start collecting
docker compose logs -f worker           # one rt_poll.done line per poll
```

## Evals

_TODO: tool-selection accuracy, answer correctness, latency, before/after numbers._

## Data & attribution

Contains information licensed under the Open Government Licence – City of Calgary.
