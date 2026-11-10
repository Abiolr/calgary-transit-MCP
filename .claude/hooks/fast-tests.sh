#!/usr/bin/env bash
# Stop hook: run the fast tests before Claude finishes a turn.
# Exit 2 + stderr = Claude sees the failure and keeps working.
# stop_hook_active = we're already continuing because of this hook; let it stop so a
# red test can't loop forever.
set -u
input=$(cat)
if [ "$(printf '%s' "$input" | jq -r '.stop_hook_active // false')" = "true" ]; then
  exit 0
fi
command -v uv >/dev/null || exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

if ! output=$(uv run --quiet pytest -m "not db" -q -x 2>&1); then
  printf 'Fast tests failed (uv run pytest -m "not db"):\n%s\n' "$(printf '%s' "$output" | tail -40)" >&2
  exit 2
fi
exit 0
