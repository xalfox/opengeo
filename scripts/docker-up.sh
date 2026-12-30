#!/usr/bin/env bash
# Rebuild and start the full OpenGeo Docker stack (Postgres + API + web).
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

echo "==> [1/3] Build + start (postgres, app, web)"
docker compose --profile ui up -d --build

echo "==> [2/3] Wait for health"
ok=0
for i in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:${AEO_WEB_PORT}/health" >/dev/null \
    || curl -sf "http://127.0.0.1:${AEO_API_PORT}/health" >/dev/null; then
    ok=1
    break
  fi
  sleep 2
done
if [ "$ok" -ne 1 ]; then
  echo "ERROR: health check failed. Try: docker compose logs app web"
  exit 1
fi

echo "==> [3/3] Seed prompts if empty"
docker compose exec -T app python -m aeo.prompts import --if-empty || true

echo ""
echo "==> Health"
curl -sf "http://127.0.0.1:${AEO_WEB_PORT}/health" | python3 -m json.tool \
  || curl -sf "http://127.0.0.1:${AEO_API_PORT}/health" | python3 -m json.tool

echo ""
echo "Dashboard: http://127.0.0.1:${AEO_WEB_PORT}"
echo "API:       http://127.0.0.1:${AEO_API_PORT}"
