#!/usr/bin/env bash
# Test DataForSEO auth — tries .env login and common variants.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV="$ROOT/.env"
PY="$ROOT/app/.venv/bin/python3"

if [[ ! -f "$ENV" ]]; then
  echo "Missing $ENV"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV" 2>/dev/null || true

PW="${DATAFORSEO_PASSWORD:-}"
if [[ -z "$PW" ]]; then
  echo "DATAFORSEO_PASSWORD empty in .env"
  exit 1
fi

try_login() {
  local login="$1"
  local code
  code=$(curl -s -u "${login}:${PW}" \
    https://api.dataforseo.com/v3/appendix/user_data \
    | "$PY" -c "import sys,json; d=json.load(sys.stdin); print(d.get('status_code','?'))")
  echo "  login=$login -> status_code=$code"
  [[ "$code" == "20000" ]]
}

echo "Testing DataForSEO credentials from .env..."
echo "Password length: ${#PW} chars"
echo

LOGINS=(
  "${DATAFORSEO_LOGIN:-}"
  "sorin@missconversion.es"
  "sorin@missconversion"
)

for l in "${LOGINS[@]}"; do
  [[ -z "$l" ]] && continue
  if try_login "$l"; then
    echo
    echo "SUCCESS — update .env: DATAFORSEO_LOGIN=$l"
    exit 0
  fi
done

echo
echo "All variants failed (401). Go to https://app.dataforseo.com/api-access"
echo "Copy the EXACT 'API login' and 'API password' shown there (Reset password if needed)."
