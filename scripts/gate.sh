#!/usr/bin/env bash
# The body of action.yml: runs the candidate, compares it, reports to the job summary.
set -euo pipefail

environment="$RUNNER_TEMP/evalgate"
# A job may use the action several times, and each run may become a baseline.
results=$(mktemp -d "$RUNNER_TEMP/evalgate-run-XXXXXX")
run="$results/run.json"
report="$results/report.md"

# evalgate gets its own environment and is called by path. `uv run` would put its Python first in
# PATH, and the agent would start without its own packages.
UV_PROJECT_ENVIRONMENT="$environment" \
  uv sync --quiet --locked --no-dev --no-editable --project "$GITHUB_ACTION_PATH"
evalgate="$environment/bin/evalgate"

"$evalgate" run "$SUITE" --out "$run" --trials "$TRIALS" --concurrency "$CONCURRENCY" \
  --timeout "$TIMEOUT" -- bash -c "$COMMAND"
echo "run=$run" >> "$GITHUB_OUTPUT"

code=0
"$evalgate" compare "$BASELINE" "$run" --max-drop "$MAX_DROP" > "$report" || code=$?
cat "$report"
cat "$report" >> "$GITHUB_STEP_SUMMARY"

case $code in
  0) verdict=pass ;;
  1) verdict=regression ;;
  3) verdict=inconclusive ;;
  *) exit "$code" ;;
esac
echo "verdict=$verdict" >> "$GITHUB_OUTPUT"

if [[ $verdict == inconclusive && $FAIL_ON_INCONCLUSIVE != true ]]; then
  echo "::warning title=evalgate::The suite is too small to tell. See the job summary."
  exit 0
fi
exit "$code"
