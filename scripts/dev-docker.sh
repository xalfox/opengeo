#!/usr/bin/env bash
# Dev: Docker (Postgres + API) + Vite hot reload.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -f "$ROOT/.env" ]; then set -a; source "$ROOT/.env"; set +a; fi
# shellcheck source=ports.sh
source "$ROOT/scripts/ports.sh"

if [ -z "${POSTGRES_PASSWORD:-}" ]; then
  echo "Set POSTGRES_PASSWORD in .env (see .env.example)"
  exit 1
fi

echo "==> [1/3] Docker stack (postgres + app)"
docker compose up -d postgres app

echo "==> [2/3] Wait for API"
sleep 3
curl -sf "http://127.0.0.1:${AEO_API_PORT}/health" | python3 -c "
import json,sys
h=json.load(sys.stdin)
print('  prompts:', h.get('active_prompts'), '| api_version:', h.get('api_version',''))
" || echo "  (API still starting — check: docker compose logs app)"

docker compose --profile ui stop web 2>/dev/null || true

echo ""
echo "==> [3/3] Vite → http://localhost:${AEO_VITE_PORT}"
"$ROOT/scripts/free-port.sh" "$AEO_VITE_PORT"
pkill -f "vite.*${ROOT}/web" 2>/dev/null || true
cd "$ROOT/web"
npm run dev
