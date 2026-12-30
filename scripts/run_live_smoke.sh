#!/usr/bin/env bash
# Live smoke: 5 prompts → DataForSEO → SQLite → API sanity checks
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/app"
DB="${SMOKE_DB_PATH:-/tmp/aeo-smoke-live.db}"
API_PORT="${SMOKE_API_PORT:-8765}"
PY="$APP/.venv/bin/python"

cd "$APP"

# Bypass Cursor sandbox proxy if present
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy 2>/dev/null || true

echo "==> [0/5] Verify DataForSEO credentials"
DB_PATH="$DB" "$PY" -m aeo.dfs_client --ping

echo "==> [1/5] Init DB at $DB"
rm -f "$DB"
DB_PATH="$DB" "$PY" -m aeo.db --init

echo "==> [2/5] Import prompts"
DB_PATH="$DB" "$PY" -m aeo.prompts import

echo "==> [3/5] Live ingestion (5 prompts, ~\$0.22 est.)"
DB_PATH="$DB" WEEKLY_BUDGET_EUR=15 "$PY" -m aeo.run --smoke --force

echo "==> [4/5] SQLite summary"
sqlite3 "$DB" <<'SQL'
.headers on
.mode column
SELECT run_id, status, n_serp_calls, n_llm_calls, printf('%.4f', cost_estimated_usd) AS cost_usd
FROM runs ORDER BY started_at DESC LIMIT 1;
SELECT '--- serp_aio ---' AS _;
SELECT prompt_id, aio_present, brand_cited FROM serp_aio;
SELECT '--- llm_responses ---' AS _;
SELECT prompt_id, engine, brand_mentioned, brand_cited, mention_signal FROM llm_responses;
SQL

echo "==> [5/5] API checks (uvicorn :$API_PORT)"
pkill -f "uvicorn aeo.api:app.*$API_PORT" 2>/dev/null || true
DB_PATH="$DB" "$PY" -m uvicorn aeo.api:app --host 127.0.0.1 --port "$API_PORT" &
UV_PID=$!
trap 'kill $UV_PID 2>/dev/null || true' EXIT

for i in $(seq 1 20); do
  curl -sf "http://127.0.0.1:$API_PORT/health" >/dev/null && break
  sleep 0.3
done

echo "--- GET /health ---"
curl -s "http://127.0.0.1:$API_PORT/health" | "$PY" -m json.tool

echo "--- GET /api/sov?cluster=backend ---"
curl -s "http://127.0.0.1:$API_PORT/api/sov?cluster=backend&weeks=4" | "$PY" -m json.tool | head -40

echo "--- GET /api/competitors/new?limit=5 ---"
curl -s "http://127.0.0.1:$API_PORT/api/competitors/new?limit=5" | "$PY" -m json.tool | head -40

echo ""
echo "Done. DB=$DB  API=http://127.0.0.1:$API_PORT  (uvicorn pid $UV_PID, Ctrl+C to stop)"
