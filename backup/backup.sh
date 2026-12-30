#!/bin/sh
# Daily pg_dump, age-encrypted, uploaded to S3-compatible storage (Contabo).
# Writes a status file the app can read. Never prints credentials.
set -u

STATUS_DIR="${BACKUP_STATUS_DIR:-/var/lib/aeo-backup}"
mkdir -p "$STATUS_DIR"
STATUS_FILE="$STATUS_DIR/status.json"

write_status() {
  # $1 configured true/false, $2 last_success or empty, $3 last_error or empty, $4 target or empty
  python3 - "$STATUS_FILE" "$1" "$2" "$3" "$4" <<'PY' 2>/dev/null || true
import json, sys
path, configured, success, error, target = sys.argv[1:6]
doc = {
    "configured": configured == "true",
    "last_success": success or None,
    "last_error": error or None,
    "last_target": target or None,
}
prev = {}
try:
    with open(path, encoding="utf-8") as handle:
        loaded = json.load(handle)
        if isinstance(loaded, dict):
            prev = loaded
except Exception:
    prev = {}
for key in ("last_restore_ok", "last_restore_rows", "last_restore_error"):
    if key in prev:
        doc[key] = prev[key]
if not success and prev.get("last_success"):
    doc["last_success"] = prev["last_success"]
if not target and prev.get("last_target") and not error:
    doc["last_target"] = prev["last_target"]
with open(path, "w", encoding="utf-8") as handle:
    json.dump(doc, handle)
PY
}

record_restore() {
  # $1 ok timestamp or empty, $2 error or empty, $3 rows json or empty
  python3 - "$STATUS_FILE" "$1" "$2" "$3" <<'PY' 2>/dev/null || true
import json, sys
path, ok, error, rows = sys.argv[1:5]
prev = {}
try:
    with open(path, encoding="utf-8") as handle:
        loaded = json.load(handle)
        if isinstance(loaded, dict):
            prev = loaded
except Exception:
    prev = {}
if ok:
    prev["last_restore_ok"] = ok
    prev["last_restore_error"] = None
else:
    prev["last_restore_error"] = error or "restore failed"
if rows:
    try:
        prev["last_restore_rows"] = json.loads(rows)
    except Exception:
        prev["last_restore_rows"] = rows
with open(path, "w", encoding="utf-8") as handle:
    json.dump(prev, handle)
PY
}

restore_test() {
  # $1 dump file. Restores into aeo_restore_test and compares row counts.
  python3 - "$1" "$DATABASE_URL" "$STATUS_FILE" <<'PY'
import json, os, subprocess, sys
from urllib.parse import urlparse

dump, database_url, status_file = sys.argv[1:4]
parsed = urlparse(database_url)
admin = parsed._replace(path="/postgres").geturl()
test_url = parsed._replace(path="/aeo_restore_test").geturl()
live_db = (parsed.path or "/aeo").lstrip("/") or "aeo"

def psql(url, sql):
    return subprocess.run(["psql", url, "-v", "ON_ERROR_STOP=1", "-c", sql], check=False, capture_output=True, text=True)

drop = psql(admin, "DROP DATABASE IF EXISTS aeo_restore_test")
if drop.returncode != 0:
    sys.stderr.write(drop.stderr)
    sys.exit(1)
created = psql(admin, "CREATE DATABASE aeo_restore_test")
if created.returncode != 0:
    sys.stderr.write(created.stderr)
    sys.exit(1)
restored = subprocess.run(
    ["pg_restore", "--no-owner", "--no-acl", "-d", test_url, dump],
    check=False, capture_output=True, text=True,
)
tables = ("prompts", "runs", "serp_aio", "llm_responses")

def counts(url):
    out = {}
    for table in tables:
        probe = subprocess.run(
            ["psql", url, "-tAc", f"SELECT COUNT(*) FROM {table}"],
            check=False, capture_output=True, text=True,
        )
        if probe.returncode != 0:
            raise SystemExit(probe.stderr.strip() or f"count failed for {table}")
        out[table] = int((probe.stdout or "0").strip() or "0")
    return out

try:
    live = counts(database_url)
    restored_counts = counts(test_url)
except SystemExit as exc:
    psql(admin, "DROP DATABASE IF EXISTS aeo_restore_test")
    sys.stderr.write(str(exc))
    sys.exit(1)
psql(admin, "DROP DATABASE IF EXISTS aeo_restore_test")
if live != restored_counts:
    sys.stderr.write(f"row mismatch live={live} restored={restored_counts} pg_restore={restored.returncode}\n")
    sys.exit(1)
print(json.dumps({"rows": live, "pg_restore_exit": restored.returncode}))
PY
}

notify_fail() {
  msg="$1"
  if [ -n "${SLACK_WEBHOOK_URL:-}" ]; then
    python3 - "$SLACK_WEBHOOK_URL" "$msg" <<'PY' || true
import json, sys, urllib.request
url, text = sys.argv[1], sys.argv[2]
body = json.dumps({"text": "[AEO Monitor] Backup falló\n" + text[:500]}).encode()
req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
try:
    urllib.request.urlopen(req, timeout=15).read()
except Exception:
    pass
PY
  fi
}

fail() {
  echo "backup failed: $1" >&2
  write_status true "" "$1" ""
  notify_fail "$1"
  exit 1
}

if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL not set, skipping backup"
  write_status false "" "DATABASE_URL not set" ""
  exit 0
fi
if [ -z "${S3_BUCKET:-}" ] || [ -z "${S3_ENDPOINT:-}" ] || [ -z "${S3_ACCESS_KEY:-}" ] || [ -z "${S3_SECRET_KEY:-}" ]; then
  echo "S3 not configured, skipping backup"
  write_status false "" "S3 not configured" ""
  exit 0
fi
if [ -z "${BACKUP_AGE_RECIPIENT:-}" ]; then
  fail "BACKUP_AGE_RECIPIENT is not set; refusing to upload an unencrypted dump"
fi

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
FILE="/tmp/aeo-${STAMP}.dump"
ENC="/tmp/aeo-${STAMP}.dump.age"
S3_PREFIX="${BACKUP_S3_PREFIX:-opengeo}"
TARGET="s3://${S3_BUCKET}/${S3_PREFIX}/aeo-${STAMP}.dump.age"

export AWS_ACCESS_KEY_ID="$S3_ACCESS_KEY"
export AWS_SECRET_ACCESS_KEY="$S3_SECRET_KEY"
export AWS_DEFAULT_REGION="${S3_REGION:-eu2}"
export AWS_REQUEST_CHECKSUM_CALCULATION=when_required
export AWS_RESPONSE_CHECKSUM_VALIDATION=when_required
mkdir -p /root/.aws
cat > /root/.aws/config <<EOF
[default]
region = ${AWS_DEFAULT_REGION}
s3 =
    addressing_style = path
EOF

pg_dump "$DATABASE_URL" -Fc -f "$FILE" || fail "pg_dump failed"
RESTORE_JSON=$(restore_test "$FILE") || {
  record_restore "" "restore test failed" ""
  fail "restore test failed"
}
record_restore "$STAMP" "" "$RESTORE_JSON"
age -r "$BACKUP_AGE_RECIPIENT" -o "$ENC" "$FILE" || fail "age encryption failed"
rm -f "$FILE"
aws s3 cp "$ENC" "$TARGET" --endpoint-url "$S3_ENDPOINT" || fail "upload failed"
rm -f "$ENC"

# Retention: 30 daily dumps, plus the 1st of each month for 12 months.
python3 - "$S3_BUCKET" "$S3_ENDPOINT" "$S3_PREFIX" <<'PY' || fail "retention pass failed"
import os, subprocess, sys
from datetime import datetime, timedelta, timezone

bucket, endpoint, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
env = os.environ.copy()
listed = subprocess.run(
    ["aws", "s3", "ls", f"s3://{bucket}/{prefix}/", "--endpoint-url", endpoint],
    check=False, capture_output=True, text=True, env=env,
)
if listed.returncode != 0:
    sys.stderr.write(listed.stderr)
    sys.exit(1)
now = datetime.now(timezone.utc)
daily_cutoff = now - timedelta(days=30)
monthly_cutoff = now - timedelta(days=366)
for line in listed.stdout.splitlines():
    parts = line.split()
    if len(parts) < 4:
        continue
    name = parts[-1]
    if not name.startswith("aeo-") or not name.endswith(".dump.age"):
        continue
    stamp = name[len("aeo-"):-len(".dump.age")]
    try:
        when = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        continue
    keep_monthly = when.day == 1 and when >= monthly_cutoff
    if when >= daily_cutoff or keep_monthly:
        continue
    subprocess.run(
        ["aws", "s3", "rm", f"s3://{bucket}/{prefix}/{name}", "--endpoint-url", endpoint],
        check=False, env=env,
    )
PY

write_status true "$STAMP" "" "$TARGET"
echo "Backup uploaded to $TARGET"
