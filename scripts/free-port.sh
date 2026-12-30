#!/usr/bin/env bash
# Kill processes listening on a TCP port (macOS/Linux).
set -euo pipefail

PORT="${1:?usage: free-port.sh <port>}"

if ! command -v lsof >/dev/null 2>&1; then
  echo "free-port: lsof not found" >&2
  exit 1
fi

PIDS=$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
if [ -z "$PIDS" ]; then
  exit 0
fi

echo "==> Freeing port $PORT (PIDs: $(echo "$PIDS" | tr '\n' ' '))"
kill $PIDS 2>/dev/null || true
sleep 0.3

REMAINING=$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
if [ -n "$REMAINING" ]; then
  kill -9 $REMAINING 2>/dev/null || true
fi
