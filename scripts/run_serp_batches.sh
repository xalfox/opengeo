#!/usr/bin/env bash
# SERP ingestion in cluster batches — survives reboots and per-prompt errors.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -f "$ROOT/.env" ]; then set -a; source "$ROOT/.env"; set +a; fi

USE_DOCKER=false
if docker compose ps app 2>/dev/null | grep -q "Up"; then
  USE_DOCKER=true
fi

ARGS=("$@")

echo "==> SERP batch runner (cluster-by-cluster, skips prompts ingested today)"
if $USE_DOCKER; then
  docker compose restart app >/dev/null
  sleep 2
  docker compose exec -T app python -m aeo.batch_serp "${ARGS[@]}"
else
  APP="$ROOT/app"
  PY="${APP}/.venv/bin/python"
  DB="${DB_PATH:-/tmp/aeo-smoke-live.db}"
  DB_PATH="$DB" "$PY" -m aeo.batch_serp "${ARGS[@]}"
fi
