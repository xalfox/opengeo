#!/usr/bin/env bash
cd "$(dirname "$0")"
export DB_PATH="${DB_PATH:-/tmp/aeo-smoke-live.db}"
exec ./scripts/run_live_full.sh
