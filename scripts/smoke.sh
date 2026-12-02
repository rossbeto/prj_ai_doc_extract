#!/usr/bin/env bash
# Smoke test of the built image: start the stack with compose under a unique project name and ephemeral host
# ports (so parallel runs never clash), check /readyz, run a small job through the worker, tear everything down.
set -euo pipefail
image=${1:-prj-ai-doc-extract:local}
project="prj-ai-doc-extract-smoke-$$"
export IMAGE="$image" APP_PORT="" DB_PORT_HOST="" REDIS_PORT_HOST=""
compose() { docker compose -p "$project" "$@"; }
trap 'compose down -v --remove-orphans >/dev/null 2>&1 || true' EXIT
compose up -d --no-build --wait --wait-timeout 180 web worker
address=$(compose port web 8000)
body=$(curl -fsS "http://$address/readyz")
echo "smoke: /readyz on $address -> $body"
[[ "$body" == *'"ready"'* ]]
curl -fsS "http://$address/" | grep -q "<h1>" && echo "smoke: UI page ok"

api="http://$address/api/v1"
curl -fsS -X POST "$api/notes" -H 'Content-Type: application/json' -d '{"title":"smoke"}' >/dev/null
job=$(curl -fsS -X POST "$api/jobs" -H 'Content-Type: application/json' -H "Idempotency-Key: smoke-$$" \
  -d '{"kind":"notes.archive_old","params":{"days":0}}')
job_id=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["id"])' "$job")
for _ in $(seq 60); do
  status=$(curl -fsS "$api/jobs/$job_id" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')
  [[ "$status" == succeeded ]] && break
  sleep 1
done
echo "smoke: job $job_id -> $status"
[[ "$status" == succeeded ]] || { compose logs worker | tail -50; exit 1; }
