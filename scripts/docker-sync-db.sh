#!/usr/bin/env bash
# Copy local SQLite into Docker volume (no image rebuild).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -f "$ROOT/.env" ]; then set -a; source "$ROOT/.env"; set +a; fi
# shellcheck source=ports.sh
source "$ROOT/scripts/ports.sh"

LOCAL_DB="${1:-/tmp/aeo-smoke-live.db}"
if [ ! -f "$LOCAL_DB" ]; then
  echo "ERROR: DB not found: $LOCAL_DB"
  exit 1
fi

VOL=$(docker volume ls --format '{{.Name}}' | grep -E 'aeo-data$' | head -1)
if [ -z "$VOL" ]; then
  echo "ERROR: no aeo-data volume. Is the stack running? docker volume ls | grep aeo"
  exit 1
fi

echo "==> Stop app (release DB lock)"
docker compose stop app

echo "==> Copy $LOCAL_DB -> volume $VOL:/data/aeo.db"
docker run --rm \
  -v "${VOL}:/data" \
  -v "$LOCAL_DB:/src.db:ro" \
  alpine sh -c "cp /src.db /data/aeo.db && chmod 644 /data/aeo.db"

echo "==> Start app"
docker compose start app
sleep 2

echo "==> Verify"
curl -sf "http://127.0.0.1:${AEO_API_PORT}/health" | python3 -m json.tool | head -12
