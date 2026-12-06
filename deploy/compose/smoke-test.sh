#!/usr/bin/env bash
# End-to-end check of the Compose stack, offline (see docker-compose.offline.yml). It builds the image, then:
#   1. runs the test suite in the image against PostgreSQL;
#   2. runs a place lookup and an inquiry over Streamable HTTP MCP, with the ledger in PostgreSQL;
#   3. starts the web API, runs an inquiry through it, and verifies that run's provenance chain;
#   4. restarts the web API and reads the same run again.
# It stops and removes the stack, volumes included, when it ends. CI runs it on every push.
#
#   bash deploy/compose/smoke-test.sh
set -euo pipefail
cd "$(dirname "$0")"

API=http://127.0.0.1:8000
compose() { docker compose -p helios-smoke -f docker-compose.yml -f docker-compose.offline.yml "$@"; }
field() { python3 -c 'import json, sys; d = json.load(sys.stdin)
for key in sys.argv[1].split("."): d = d[key]
print(json.dumps(d) if isinstance(d, (dict, list, bool)) or d is None else d)' "$1"; }

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "--- smoke test failed (exit $status); recent logs:"
    compose logs --no-color --tail=60 || true
  fi
  compose --profile test down --volumes --remove-orphans >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

wait_for_run() {
  local run_id=$1 status job
  for _ in $(seq 1 120); do
    job=$(curl -fsS "$API/inquiry/$run_id")
    status=$(field status <<<"$job")
    if [ "$status" = completed ] || [ "$status" = failed ]; then
      printf '%s' "$job"
      return 0
    fi
    sleep 1
  done
  echo "run $run_id did not finish in 120 s" >&2
  return 1
}

echo "==> build"
compose build

echo "==> test suite against PostgreSQL"
compose --profile test run --rm tests

echo "==> place lookup over HTTP MCP"
compose run --rm demo

echo "==> inquiry over HTTP MCP"
compose run --rm inquiry

echo "==> web API"
compose up --detach --wait web
curl -fsS "$API/health"; echo
run_id=$(curl -fsS -X POST "$API/inquiry" -H 'Content-Type: application/json' \
  -d '{"question": "When is the rainy season in Khon Kaen?", "debate": true, "locale": "th-TH"}' | field run_id)
echo "run $run_id"
job=$(wait_for_run "$run_id")
[ "$(field status <<<"$job")" = completed ] || { echo "run failed: $(field error <<<"$job")"; exit 1; }
[ "$(field result.ok <<<"$job")" = true ] || { echo "the run's records did not verify"; exit 1; }
[ "$(field result.complete <<<"$job")" = true ] || { echo "not every research question was answered"; exit 1; }
[ "$(field result.localized_brief.locale <<<"$job")" = th-TH ] || { echo "no Thai brief"; exit 1; }
echo "answered, verified, Thai brief present"

echo "==> provenance check of the web run"
compose run --rm --entrypoint python demo -m helios_prov verify "$run_id"

echo "==> web API restart keeps the run"
compose restart web
compose up --detach --wait web
[ "$(curl -fsS "$API/inquiry/$run_id" | field status)" = completed ] || { echo "run lost after restart"; exit 1; }
echo "run $run_id still readable after the restart"

echo "==> smoke test passed"
