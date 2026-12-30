#!/bin/sh
# Record that off-site backup is configured, before the first cron run.
set -u
STATUS_DIR="${BACKUP_STATUS_DIR:-/var/lib/aeo-backup}"
mkdir -p "$STATUS_DIR"
if [ -n "${S3_BUCKET:-}" ] && [ -n "${S3_ENDPOINT:-}" ] && [ -n "${S3_ACCESS_KEY:-}" ] && [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  configured=true
else
  configured=false
fi
if [ ! -f "$STATUS_DIR/status.json" ]; then
  printf '{"configured": %s, "last_success": null, "last_error": null, "last_target": null}\n' "$configured" > "$STATUS_DIR/status.json"
fi
