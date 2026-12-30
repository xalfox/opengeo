#!/bin/sh
set -e

echo "Waiting for PostgreSQL..."
until python - <<'PY'
import os, sys
import psycopg

live = os.environ["DATABASE_URL"]
try:
    psycopg.connect(live).close()
except Exception:
    sys.exit(1)

demo_flag = (os.environ.get("AEO_DEMO_MODE") or "").strip().lower()
if demo_flag in {"1", "true", "yes", "on"}:
    # Live Postgres can accept connections before the isolated demo DB exists.
    # Create it here so migrate/psql never race a missing aeo_demo on first start.
    try:
        from aeo.dataset import effective_database_url, ensure_demo_postgres_database
        from aeo.settings import clear_settings_cache

        clear_settings_cache()
        ensure_demo_postgres_database()
        target = effective_database_url(live)
        psycopg.connect(target).close()
    except Exception:
        sys.exit(1)

sys.exit(0)
PY
do
  sleep 2
done

python -m aeo.db --migrate
python -m aeo.prompts import --if-empty

# Prefer DB system_config crons (falls back to env defaults).
python - <<'PY'
from aeo.schedule import write_crontab
write_crontab("/tmp/crontab")
print("Wrote /tmp/crontab from system_config/env")
PY
supercronic /tmp/crontab &

# --workers 1: MCP sessions are in-memory (Streamable HTTP).
exec uvicorn aeo.api:app --host 0.0.0.0 --port 8000 --workers 1
