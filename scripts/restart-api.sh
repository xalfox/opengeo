#!/usr/bin/env bash
# Restart local API with latest code (127.0.0.1:$AEO_API_PORT, hot reload).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/app"
DB="${DB_PATH:-/tmp/aeo-smoke-live.db}"
PY="$APP/.venv/bin/python"

if [ -f "$ROOT/.env" ]; then set -a; source "$ROOT/.env"; set +a; fi
# shellcheck source=ports.sh
source "$ROOT/scripts/ports.sh"

echo "==> Stopping old uvicorn on :${AEO_API_PORT}"
pkill -f "uvicorn aeo.api:app.*${AEO_API_PORT}" 2>/dev/null || true
sleep 1

if lsof -i ":${AEO_API_PORT}" -sTCP:LISTEN 2>/dev/null | grep -q Python; then
  echo "ERROR: port ${AEO_API_PORT} still in use."
  exit 1
fi

echo "==> Starting API with --reload (DB=$DB)"
cd "$APP"
DB_PATH="$DB" "$PY" -m uvicorn aeo.api:app --host 127.0.0.1 --port "$AEO_API_PORT" --reload
