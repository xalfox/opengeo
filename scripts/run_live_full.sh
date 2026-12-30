#!/usr/bin/env bash
# Live full weekly run: all active prompts → DataForSEO → SQLite
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/app"
DB="${DB_PATH:-/tmp/aeo-smoke-live.db}"
LOG="${RUN_LOG:-/tmp/aeo-run-$(date +%Y%m%d-%H%M%S).log}"
PY="$APP/.venv/bin/python"

cd "$APP"

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy SOCKS_PROXY SOCKS5_PROXY 2>/dev/null || true

echo "==> [0/4] Verify DataForSEO credentials"
DB_PATH="$DB" "$PY" -m aeo.dfs_client --ping

echo "==> [1/4] Ensure DB + prompts at $DB"
DB_PATH="$DB" "$PY" -m aeo.db --init
DB_PATH="$DB" "$PY" -m aeo.prompts import

ACTIVE=$(sqlite3 "$DB" "SELECT COUNT(*) FROM prompts WHERE status='active';")
echo "    Active prompts: $ACTIVE"

echo "==> [2/4] Full weekly run (est. ~\$6–8, all active prompts)"
echo "    Logging to $LOG"
DB_PATH="$DB" WEEKLY_BUDGET_EUR=15 "$PY" -m aeo.run --force 2>&1 | tee "$LOG"

echo "==> [3/4] Run summary"
sqlite3 "$DB" <<'SQL'
.headers on
.mode column
SELECT run_id, status, n_prompts, n_serp_calls, n_llm_calls,
       printf('%.2f', cost_estimated_usd) AS cost_est_usd,
       printf('%.2f', cost_actual_usd) AS balance_usd
FROM runs ORDER BY started_at DESC LIMIT 1;
SELECT '--- serp ---' AS _;
SELECT COUNT(*) AS serp_rows, SUM(aio_present) AS aio_present, SUM(brand_cited) AS brand_cited FROM serp_aio
WHERE run_id = (SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1);
SELECT '--- llm ---' AS _;
SELECT engine, COUNT(*) AS n, SUM(brand_mentioned) AS mentioned, SUM(brand_cited) AS cited
FROM llm_responses
WHERE run_id = (SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1)
GROUP BY engine;
SQL

echo "==> [4/4] Done. DB=$DB  LOG=$LOG"
