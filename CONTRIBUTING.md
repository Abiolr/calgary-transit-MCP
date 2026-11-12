# Contributing

## Setup

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync --all-extras
docker compose up -d db          # Postgres + PostGIS on localhost:5432
uv run yyc-transit-migrate       # or: uv run alembic upgrade head
uv run yyc-transit-worker        # load the schedule and start polling
```

**macOS tip.** If `import yyc_transit` fails outside pytest, the venv's `.pth` file has been
flagged hidden. This happens with projects on the Desktop or other synced folders, and
Python 3.12+ skips hidden `.pth` files. Either keep the venv elsewhere
(`export UV_PROJECT_ENVIRONMENT=~/.venvs/calgary-transit`) or prefix commands with
`PYTHONPATH=src`.

## Checks

All three must pass before a commit:

```bash
uv run ruff check . && uv run ruff format .
uv run pyright
uv run pytest -m "not db"        # fast tests, no Docker
```

- **Database tests:** `uv run pytest` also runs the `db` tests against a throwaway PostGIS
  container (testcontainers, needs Docker).
- **Live tests:** tests marked `live` hit the City's feeds and never run by default.
- **Fixtures:** tests use the tiny feed in `tests/fixtures/gtfs_mini/` and saved realtime
  snapshots in `tests/fixtures/rt/`, never the real feed.
- **CI** (`.github/workflows/ci.yml`) runs on every pull request and push to `main`:
  - lint and pyright;
  - the full test suite, including `db`, on Python 3.12 and 3.13;
  - the wheel build and install;
  - a check that the Docker image puts Calgary at UTC-6 in winter.

  Changes go to `main` through pull requests.

## Conventions

[CLAUDE.md](CLAUDE.md) is the source of truth for conventions and for GTFS and realtime feed
gotchas; read it before changing ingest or the poller. In short:

- **Plain SQL:** all SQL is in `db/queries.py`, run through psycopg 3; no ORM.
- **Tool logic:** each tool is a plain function in `tools/` that returns a Pydantic model.
  `server.py` only connects them to MCP.
- **Small outputs:** tool results are capped and rounded. Bad input raises `ToolError` with a
  message the model can act on.
- **Schema changes:** every change is a new migration in `src/yyc_transit/migrations/versions/`.
- **No timezone conversion in SQL.** Calgary local time is computed in Python.

Try the tools against your database without MCP:
`PYTHONPATH=src uv run python -m scripts.try_tools`. Or inspect the server:
`npx @modelcontextprotocol/inspector uv run yyc-transit-mcp`.

## Evals

The suite (`evals/`) runs Claude against the MCP server on 40 questions. It uses a frozen
database snapshot (`transit_eval`) and a frozen clock (`YYC_TRANSIT_NOW`), so answers are
reproducible. Ground truth comes from SQL.

```bash
scripts/snapshot_eval_db.sh                 # freeze the live DB into transit_eval
uv run python -m evals.run --review         # render cases + ground truth; no API calls
uv run python -m evals.run                  # full run (paid; needs ANTHROPIC_API_KEY)
uv run python -m evals.run --regrade        # re-score saved answers; no API calls
uv run yyc-transit-agent --snapshot "When's the next 3 at Centre St and 16 Ave?"
```

The grader, ground truth, cases and runner are hashed. After changing any of them, the next
run refuses until it's started with `--approve-harness`, so the scoring can't drift silently.
Read failures before trusting a score: grader bugs look like model failures.

## Releasing

1. Update the version in `pyproject.toml` and `server.json` (both of its `version` fields),
   and add a `CHANGELOG.md` entry. `tests/test_release.py` checks these agree.
2. `uv build`, then `uvx twine check dist/*`. Publish with `uv publish`.
3. `mcp-publisher login github`, then `mcp-publisher validate`, then `mcp-publisher publish`.
   The README's `mcp-name:` marker must match `server.json` `name`.
