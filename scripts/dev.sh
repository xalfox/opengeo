#!/usr/bin/env bash
# Dev stack: API (127.0.0.1:$AEO_API_PORT) + Vite ($AEO_VITE_PORT).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/app"
WEB="$ROOT/web"
DB="${DB_PATH:-/tmp/aeo-smoke-live.db}"
PY="$APP/.venv/bin/python"

if [ -f "$ROOT/.env" ]; then set -a; source "$ROOT/.env"; set +a; fi
# shellcheck source=ports.sh
source "$ROOT/scripts/ports.sh"

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy 2>/dev/null || true

pkill -f "uvicorn aeo.api:app.*127.0.0.1:${AEO_API_PORT}" 2>/dev/null || true

echo "==> API  http://127.0.0.1:${AEO_API_PORT}  (DB=$DB)"
DB_PATH="$DB" "$PY" -m uvicorn aeo.api:app --host 127.0.0.1 --port "$AEO_API_PORT" --reload &
API_PID=$!

cleanup() {
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

for i in $(seq 1 30); do
  curl -sf "http://127.0.0.1:${AEO_API_PORT}/health" >/dev/null && break
  sleep 0.2
done

echo "==> Web  http://localhost:${AEO_VITE_PORT}"
"$ROOT/scripts/free-port.sh" "$AEO_VITE_PORT"
pkill -f "vite.*${ROOT}/web" 2>/dev/null || true
cd "$WEB"
npm run dev
