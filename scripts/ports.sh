#!/usr/bin/env bash
# Shared port defaults — source from dev scripts after loading project .env
AEO_API_PORT="${AEO_API_PORT:-8100}"
AEO_WEB_PORT="${AEO_WEB_PORT:-8180}"
AEO_VITE_PORT="${AEO_VITE_PORT:-5180}"
export AEO_API_PORT AEO_WEB_PORT AEO_VITE_PORT
