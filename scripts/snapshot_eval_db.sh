#!/usr/bin/env bash
# Freeze the live database into `transit_eval` for reproducible evals.
#
# Evals run the MCP server against transit_eval with YYC_TRANSIT_NOW set to the instant
# recorded in evals/snapshot.json, so every run, rep and grader sees the same world.
# The worker never writes to transit_eval. Re-run this to refresh the snapshot (answers
# change, but ground truth is recomputed from the same snapshot, so grading stays fair).
set -euo pipefail
cd "$(dirname "$0")/.."

db() { docker compose exec -T db "$@"; }

# Only snapshot a healthy moment: fresh trip updates, no fetch error.
status=$(db psql -U transit -d transit -tAc "
  SELECT CASE
    WHEN error IS NOT NULL THEN 'error: ' || error
    WHEN fetched_at - header_ts > interval '120 seconds' THEN 'stale'
    ELSE 'ok' END
  FROM rt_feed_status WHERE feed = 'trip_updates'")
if [ "$status" != "ok" ]; then
  echo "trip_updates feed is not healthy right now ($status); try again in 30 s." >&2
  exit 1
fi

db dropdb -U transit --if-exists transit_eval
db createdb -U transit -T template0 transit_eval
db sh -c 'pg_dump -U transit transit | psql -q -U transit -d transit_eval' >/dev/null

snapshot_at=$(db psql -U transit -d transit_eval -tAc \
  "SELECT to_char(header_ts AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"+00:00\"')
   FROM rt_feed_status WHERE feed = 'trip_updates'")
counts=$(db psql -U transit -d transit_eval -tAc \
  "SELECT (SELECT count(*) FROM rt_stop_predictions) || ' predictions, '
       || (SELECT count(*) FROM stop_delays) || ' history rows'")

cat > evals/snapshot.json <<JSON
{
  "database_url": "postgresql://transit:transit@localhost:5432/transit_eval",
  "snapshot_at": "$snapshot_at",
  "taken_at": "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"
}
JSON
echo "transit_eval frozen at $snapshot_at ($counts)"
