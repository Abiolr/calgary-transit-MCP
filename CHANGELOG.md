# Changelog

## Unreleased

- **Hosted server:** a public instance runs on Railway at
  `https://mcp-production-5d8ac39d.up.railway.app/mcp`; the README explains how to connect
  and how it's deployed.

## 0.1.0 (2026-11-17)

First release.

- **Six read-only tools:** `find_stops`, `next_arrivals`, `route_alerts`, `vehicles_on_route`,
  `route_reliability`, `compare_routes`.
- **Worker:** loads the static schedule nightly and polls GTFS-Realtime every 30 s, keeping
  live state and one-row-per-stop-visit delay history.
- **Feed cleanup:** handles the +24 h evening timestamps, junk times, split trips, CTrain
  predictions about an hour off, and stale or truncated feeds.
- **Migrations:** ship in the package and run with `yyc-transit-migrate`.
- **Docker Compose self-hosting:** database, migrations, worker and MCP server
  (streamable HTTP on port 8000).
- **Optional `agent` extra:** `yyc-transit-agent` asks Claude a question through the tools.
- **Route names:** stops, arrivals and alerts show CTrain and MAX lines by name
  (`Red Line (201)`, `MAX Teal (MT)`); station searches list CTrain platforms first;
  `find_stops` takes a `route` to keep only the stops that route serves.
- **Eval suite:** 40 cases with SQL ground truth. Baseline 94.2% answer accuracy with
  Claude Haiku 5.5; 100% after the route-name fixes.
