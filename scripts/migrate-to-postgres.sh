#!/usr/bin/env bash
# Export SQLite from legacy volume and import into running Postgres stack.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -f .env ]; then set -a; source .env; set +a; fi
: "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in .env}"

SRC="${1:-/tmp/aeo-export.db}"
VOL="${AEO_SQLITE_VOLUME:-}"
if [ -z "$VOL" ]; then
  VOL=$(docker volume ls --format '{{.Name}}' | grep -E 'aeo-data$' | head -1 || true)
fi
if [ -z "$VOL" ]; then
  echo "ERROR: no aeo-data volume. Set AEO_SQLITE_VOLUME or start the stack first."
  exit 1
fi

echo "==> Export SQLite from volume $VOL"
docker run --rm -v "${VOL}:/data" -v "$(dirname "$SRC"):/out" alpine \
  cp /data/aeo.db "/out/$(basename "$SRC")"

echo "==> Ensure postgres + app are up"
docker compose up -d postgres app
sleep 5

echo "==> Copy into app container"
docker cp "$SRC" "$(docker compose ps -q app):/tmp/aeo-migrate.db"

echo "==> Migrate"
docker compose exec app sh -c 'python -m aeo.migrate_sqlite --source /tmp/aeo-migrate.db --target "$DATABASE_URL"'

echo "==> Verify counts"
docker compose exec app sh -c 'python -m aeo.migrate_sqlite --target "$DATABASE_URL" --verify-only'

echo "==> KPI sample"
curl -sf "http://127.0.0.1:${AEO_API_PORT:-8100}/api/kpis?latest_run=1" | python3 -m json.tool | head -20
