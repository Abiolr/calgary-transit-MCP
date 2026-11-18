# CLAUDE.md

Context for Claude Code. Keep this file short and current. Update it whenever you
discover a convention, a gotcha, or a command worth remembering.

## What this project is

An MCP server that exposes Calgary Transit data to AI assistants:
live arrivals, service alerts, vehicle positions, and **historical on-time
reliability** computed from archived GTFS-Realtime trip updates. Plus a small
agent and an eval suite that measures how well an LLM uses the tools.

Data comes from the City of Calgary open data portal under the
Open Government Licence – City of Calgary. Attribution is required in the
README and in tool output metadata.

## Architecture

```
static GTFS zip ──nightly──▶ ingest ──▶ Postgres + PostGIS ◀── MCP server (MCPServer)
GTFS-RT feeds   ──every 30s─▶ poller ──▶ live state + delay history     │
                                                                         ▼
                                                              agent + eval harness
```

- `src/yyc_transit/ingest/`  – load static GTFS into Postgres (nightly)
- `src/yyc_transit/realtime/` – poll + parse GTFS-RT protobuf, write live state and delay history
- `src/yyc_transit/db/`       – connection pool and SQL queries (plain SQL, psycopg 3)
- `src/yyc_transit/migrations/` – Alembic migrations, shipped in the package (`yyc-transit-migrate`)
- `src/yyc_transit/tools/`    – pure functions behind each MCP tool (testable without MCP)
- `src/yyc_transit/server.py` – MCP server (SDK v2 `MCPServer`, formerly FastMCP); thin wrappers around `tools/`
- `src/yyc_transit/worker.py` – APScheduler process running ingest + poller
- `src/yyc_transit/agent/`    – Anthropic SDK agent that talks to the MCP server
- `evals/`                    – eval questions, ground-truth SQL, runner

Two processes in production: **worker** (always-on) and **mcp server**.

## Commands

```bash
uv sync --all-extras                 # install everything
docker compose up -d db              # start Postgres + PostGIS (`up -d`: db, migrate, worker, mcp)
uv run yyc-transit-migrate           # run migrations (= uv run alembic upgrade head)
uv run pytest                        # tests (db tests need Docker)
uv run pytest -m "not db"            # fast tests only
uv run ruff check . && uv run ruff format .
uv run pyright
uv run yyc-transit-mcp               # MCP server over stdio
npx @modelcontextprotocol/inspector uv run yyc-transit-mcp   # MCP Inspector
uv run yyc-transit-worker            # ingest + poller
scripts/snapshot_eval_db.sh          # freeze live DB into transit_eval for evals
uv run python -m evals.run --review  # render cases + oracle/null checks, no API
uv run python -m evals.run           # run eval suite (paid; needs ANTHROPIC_API_KEY)
uv run yyc-transit-agent "question"  # ask the agent (--snapshot for eval data)
```

CI (`.github/workflows/ci.yml`, every PR and push to main) runs lint + pyright, the full
pytest suite incl. `db` on 3.12/3.13 (with `PYTHONTZPATH=""`, so the pinned `tzdata` is used),
the wheel build/install, and a UTC-6 check inside the Docker image.

## Conventions

- Python 3.12, type hints everywhere, pyright must pass.
- **Plain SQL** in `db/queries.py` via psycopg 3. No ORM. SQLAlchemy is only there for Alembic.
- Every schema change is an Alembic migration. Never edit the DB by hand.
- Tool logic lives in `tools/` as plain functions that take a connection and return
  Pydantic models. `server.py` only wires them to MCP. Test the functions directly.
- Tool outputs must be **small**: cap rows (default 10), round numbers, no raw dumps.
- Bad tool input raises `ToolError` with a message the model can act on ("use find_stops first").
- Try the tools against the real DB: `PYTHONPATH=src uv run python -m scripts.try_tools`.
- Every tool response includes `data_as_of` and, for live data, `is_stale`.
- Tests first: write a failing test, then implement.
- Tests use the tiny fixture feed in `tests/fixtures/gtfs_mini/`, never the real feed
  (10 MB zip, ~930k stop_times).
- Never hit live City feeds in tests. Tests that do must be marked `@pytest.mark.live`.
- Use structlog; no `print()` outside the CLI.
- Never commit without `ruff`, `pyright` and `pytest -m "not db"` passing.

## GTFS gotchas (add to this list as you hit them)

- `stop_times` can exceed 24:00:00 (e.g. `25:15:00` = 1:15 a.m. the next calendar day,
  same service day). Store as seconds since service-day start, not as `time`.
- Service days are defined by `calendar.txt` plus exceptions in `calendar_dates.txt`
  (exception_type 1 = added, 2 = removed). Holidays live there.
- All times are America/Edmonton. Be explicit about timezones; never use naive datetimes for wall-clock.
- **Alberta stopped changing clocks in November 2026**: America/Edmonton is UTC-6 year-round
  from then on. Older tzdata still says UTC-7 in winter and silently shifts every time by an
  hour. `tests/test_gtfs_time.py` guards this; keep tzdata current (system + `tzdata` pkg).
- **The postgis image's tzdata is 2024a** (predates the change), so Postgres converts Calgary
  time wrong by an hour all winter. **Never use `AT TIME ZONE` in SQL**; compute local times
  in Python and pass them in. `test_queries_never_convert_timezones_in_sql` enforces this.
- Do date math in UTC. Aware-datetime arithmetic in one zone is wall-clock based and ignores
  DST shifts (see `gtfs_time.service_time_to_datetime`). Historical delay data from before
  Nov 2026 still has DST days.
- The static feed is replaced every few months. GTFS-RT `trip_id`s only match the
  **current** static feed. Handle the rollover and log unmatched trip_ids.
- Calgary's `agency.txt` has no `agency_id` (legal for single-agency feeds); the loader
  falls back to `agency_name`. Its `stops.txt` pads `stop_lat` with spaces; values are stripped.
- Holidays are real `calendar_dates` swaps: on 2026-11-11 weekday services are removed and
  Saturday services added. Always go through `service_days.active_service_ids`.
- **GTFS-RT trip updates have no `delay` field**, only absolute times, and no `start_date`.
  The poller derives service date + delay from static `stop_times` (`realtime.parse.resolve_delay`).
- **After 18:00 local, most RT predictions are exactly +24 h**: the producer stamps them with
  the UTC date. `resolve_delay` folds differences into ±12 h; never trust raw RT timestamps.
- RT feeds contain garbage times (near epoch 0, vehicle timestamps from 1988). Anything before
  2001 is dropped; vehicle times >10 min from the header fall back to the header.
- RT `route_id` is the static id prefix (`306` vs `306-20800`, short name `MT`). Resolve routes via
  `trip_id`; alerts are mapped in `poller._route_id_map`.
- Alert `header_text` is empty; text is HTML in `description_text`. Use the parsed `rt_alerts`.
- The portal often serves a damaged `.pb` (DecodeError; ~1 in 3 trip-update downloads on
  2026-11-17, in runs of 2-5). `feeds.fetch_feed` downloads it **once** more after 5 s and logs
  sizes (`rt_feed.damaged_retry`); if that fails too, the error goes to `rt_feed_status` and
  the next poll tries again. One retry, not a loop; network errors aren't retried.
- **CTrain predictions arrive ~1 h late** (every Red/Blue Line trip since 2026-11-09), as if
  the producer still used UTC-7. Confirmed 2026-11-11: stops due within minutes were predicted
  an hour out; buses are fine. The poller shifts CTrain delays of +55-65 min back an hour
  (`ctrain_hour_offsets` in `rt_poll.done`; goes to 0 when the City fixes it) and keeps them
  out of `stop_delays` until the residual 0-5 min early is checked against real arrivals.
- **Trip updates can split one trip into two entities** (same entity id and trip_id,
  overlapping stops; ~10% of trips from 2026-11-10). `parse_trip_updates` merges them and
  drops stops where fragments disagree (`duplicate_conflicts`). Live tables assume one row
  per trip / stop: dedupe before COPY.
- The vehicle positions feed has buses only; CTrain positions aren't published.
- Calgary stop names: `SB Centre ST N @ 16 AV N`, several bays per intersection, and CTrain
  platforms often lack "station" (`WB City Hall/Bow Valley College`). See `tools/stops.py`.
- Live feeds can be stale or empty. Check the FeedHeader timestamp; never present stale
  data as live.

## Environment gotchas

- On this Mac, something re-flags `.venv/**/*.pth` as macOS-hidden within seconds, and
  Python 3.12+ skips hidden `.pth` files, so `import yyc_transit` fails outside pytest
  and Docker. Fix in use: `UV_PROJECT_ENVIRONMENT=~/.venvs/calgary-transit` (venv off the
  Desktop)
  (pytest has `pythonpath = ["src"]`). Workaround: `PYTHONPATH=src uv run ...`.

- Logs are JSON with a `message` key (Railway displays that field); `log.exception` prints
  the traceback.

## Evals

- Evals run against a frozen DB snapshot (`transit_eval`) and a frozen clock
  (`YYC_TRANSIT_NOW`), so answers are reproducible. Ground truth comes from SQL, never an LLM.
- The grader, ground truth, cases and runner are hashed; after changing them the run needs
  `--approve-harness`, which is the user's call. Agent/tool descriptions are not hashed.
- Read failures before trusting a score: the first baseline had 11 of 19 failures that were
  grader bugs. Re-score saved answers with `--regrade` (no API).

## Release

- Version lives in `pyproject.toml` and twice in `server.json`; `tests/test_release.py` checks
  they agree and that README carries the `mcp-name:` marker. Steps in CONTRIBUTING.md.
- Releases publish from `release.yml` on a `v*` tag pushed from `main` (PyPI trusted
  publishing + MCP Registry OIDC). Don't `uv publish` by hand.
- README is the PyPI page: use absolute GitHub URLs for repo links.

## Scope (do NOT build)

- No multi-leg trip planner. Direct routes only.
- No web UI until the server, worker and evals are solid.
- No Redis, Kafka, vector DB, LangChain. Add infra only with a measured reason.

## Working with me

- Use plan mode before any new feature. Show the plan; I will push back.
- Explain non-obvious choices (indexes, caching, schema) in one or two sentences.
- If something is ambiguous, ask instead of guessing.
