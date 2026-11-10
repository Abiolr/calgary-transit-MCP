# Build plan

Three weeks, one phase at a time. Each checkbox is roughly one Claude Code session.
Start every session with plan mode, end it with tests passing and a commit.

## Week 1 – Data foundation

- [ ] **Claude Code setup.** Read CLAUDE.md and fix anything you disagree with. Then ask
      Claude Code to help you write `.claude/settings.json`: allowed commands, a deny rule
      for `.env`, and hooks that run ruff after edits and the fast tests when it stops.
      Understand every line before you accept it.
- [x] **Schema design (plan mode).** Tables for agency, routes, stops (PostGIS point),
      trips, stop_times (times as seconds-since-service-day), calendar, calendar_dates,
      feed_versions. Decide indexes. Write it as an Alembic migration.
- [x] **Static ingest.** Load `tests/fixtures/gtfs_mini/` into the DB. Tests check row
      counts, a 25:xx:xx stop_time, and a calendar_dates removal.
- [x] **Real feed ingest.** Download the real zip, load it in a transaction, record a
      `feed_versions` row. Measure how long it takes and write it in the README.
- [x] **Service-day logic.** `active_service_ids(date)` handling calendar + exceptions.
      Test against a holiday in the fixture.

## Week 2 – Realtime + tools

- [x] **RT parsing.** Parse the three protobuf feeds into Pydantic models.
      Save one real snapshot of each into `tests/fixtures/rt/` and test against those.
- [x] **Poller + delay history.** Every 30s: update live state; for each stop a trip
      has passed, upsert ONE row (trip, stop, service_date, scheduled, observed, delay).
      Log unmatched trip_ids. Detect stale feeds.
- [x] **Tools, one per session:** `find_stops` → `next_arrivals` → `route_alerts` →
      `vehicles_on_route` → `route_reliability` → `compare_routes`.
      Each: failing test → implementation → check in MCP Inspector.
- [ ] **Deploy worker early.** Delay history only accumulates while the worker runs.
      Get it on an always-on host by mid-week 2 so you have weeks of data by the end.
      *(2026-11-09: running in local Docker; gaps whenever the Mac sleeps.)*

## Week 3 – Agent, evals, ship

- [x] **Agent CLI.** Anthropic SDK tool-use loop over the MCP server.
- [ ] **Eval suite.** *(2026-11-10: 40 cases, runner and grader built; baseline run, regrade pending.)* ~40 questions in `evals/questions.yaml`. Ground truth computed by
      SQL, not by an LLM. Metrics: tool-selection accuracy, answer correctness, latency,
      tokens. Save a results JSON per run.
- [ ] **Iterate on tool descriptions** and record the before/after accuracy. This is
      your best resume number.
- [ ] **CI:** lint, typecheck, tests, and evals (evals on a schedule or manual trigger, since they cost money).
- [ ] **Ship:** publish to PyPI, list on MCP registries, README with demo GIF,
      attribution, architecture diagram, and real numbers.
- [ ] **Write-up:** short post covering the hardest GTFS problem you hit and the eval results.

## Numbers to collect along the way (for the resume)

- Static ingest time and row counts
- Poll success rate, p50/p95 tool latency
- Days / rows of delay history
- Eval accuracy before and after description tuning
- Installs / stars after launch
