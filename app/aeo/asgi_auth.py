"""Pure ASGI API-key + session auth middleware.

Uses raw ASGI (not BaseHTTPMiddleware) so MCP Streamable HTTP / SSE is not broken.

Ronda 7 (R1) — auth order:
  1. Public: /health, GET /api/share/* (token is the capability),
     auth-open paths (login/logout).
  2. Valid dashboard session → role gates (no API key required — browser flow).
  3. Sessionless callers: valid API key (master/admin) → service identity,
     role from X-AEO-Role (admin by default). MCP is key-only, always service.
  4. Sessionless + keyless when keys are configured → 401 (always).
     Open mode (no keys configured) preserved for dev/tests unless
     AEO_REQUIRE_USER_SESSION=true (then 401 as well).
  5. /api/admin/* requires role=admin for everyone (403 otherwise);
     per-route verify_admin_key keeps the stricter admin-key semantics.
"""

from __future__ import annotations

import json
import secrets
from typing import Any
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

from aeo.db import db_session
from aeo.settings import get_settings
import os


def _keys_match(provided: str, candidate: str) -> bool:
    if not provided or not candidate or len(provided) != len(candidate):
        return False
    return secrets.compare_digest(provided, candidate)


PUBLIC_EXACT = frozenset({"/health", "/api/health"})

ADMIN_PATH_PREFIX = "/api/admin/"


def _headers_map(scope: Scope) -> dict[str, str]:
    return {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in scope.get("headers", [])
    }


def _parse_cookies(cookie_header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in cookie_header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        out[name.strip()] = value.strip()
    return out


def _extract_api_key(headers: dict[str, str], query_string: bytes) -> str:
    provided = headers.get("x-api-key") or headers.get("x-admin-key") or ""
    if provided:
        return provided
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    qs = parse_qs(query_string.decode("latin-1"), keep_blank_values=False)
    vals = qs.get("api_key") or []
    return (vals[0] if vals else "").strip()


async def _send_json(send: Send, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class ApiKeyAuthMiddleware:
    """Gate /api/* and /mcp* behind session or AEO_API_KEY; resolve dashboard session for REST."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or ""
        method = (scope.get("method") or "GET").upper()

        if path in PUBLIC_EXACT:
            await self.app(scope, receive, send)
            return

        # Read-only share links: no API key and no session (token is the capability).
        if path.startswith("/api/share/") and method == "GET":
            scope.setdefault("state", {})["user"] = None
            await self.app(scope, receive, send)
            return

        # Only protect API + MCP (and OpenAPI docs when present).
        if not (
            path.startswith("/api/")
            or path.startswith("/mcp")
            or path in {"/docs", "/redoc", "/openapi.json"}
            or path.startswith("/docs/")
            or path.startswith("/redoc/")
        ):
            await self.app(scope, receive, send)
            return

        from aeo.auth_users import (
            SESSION_COOKIE,
            mutation_forbidden_for_role,
            path_is_auth_open,
            resolve_session,
            service_admin_user,
            ensure_auth_tables,
        )

        settings = get_settings()
        headers = _headers_map(scope)
        # Accept env key, DB override, and admin key. Read DB
        # explicitly so a stale settings cache cannot drop a rotated key.
        env_key = (os.environ.get("AEO_API_KEY") or "").strip()
        admin_key = (settings.aeo_admin_key or "").strip()
        db_key = ""
        try:
            from aeo.system_config import get_config_value

            stored = get_config_value("aeo_api_key")
            if stored:
                db_key = str(stored).strip()
        except Exception:
            db_key = ""
        # A rotated DB key immediately replaces the bootstrap env key.
        effective_key = db_key or (settings.aeo_api_key or "").strip() or env_key

        # Auth-open paths (login/logout) never
        # require a key or session — must run BEFORE the key gate, otherwise
        # the SPA login itself would 401 once nginx stops injecting keys.
        if path_is_auth_open(path):
            scope.setdefault("state", {})["user"] = None
            await self.app(scope, receive, send)
            return

        keys_configured = bool(effective_key or env_key)

        # 1) Session first — browsers authenticate with the cookie, no key.
        cookies = _parse_cookies(headers.get("cookie", ""))
        session_id = cookies.get(SESSION_COOKIE)
        user: dict[str, Any] | None = None
        if session_id:
            with db_session() as conn:
                ensure_auth_tables(conn)
                user = resolve_session(conn, session_id)

        # Cookie-authenticated browser mutations must come from this origin.
        # Compare hostnames only: nginx `$host` drops the port, Origin does not.
        if user is not None and method in {"POST", "PATCH", "PUT", "DELETE"}:
            origin = (headers.get("origin") or "").strip()
            peer = ""
            client = scope.get("client")
            if isinstance(client, (list, tuple)) and client:
                peer = str(client[0] or "")
            from aeo.rate_limit import peer_is_trusted

            forwarded_host = (headers.get("x-forwarded-host") or "").strip()
            host = (
                forwarded_host
                if forwarded_host and peer_is_trusted(peer)
                else (headers.get("host") or "")
            ).strip()
            if origin and host:
                from urllib.parse import urlsplit

                origin_name = (urlsplit(origin).hostname or "").lower()
                request_name = host.split(",")[0].strip().split(":")[0].lower()
                if origin_name and request_name and origin_name != request_name:
                    await _send_json(send, 403, {"detail": "Cross-origin request blocked"})
                    return

        if user is None and keys_configured:
            provided = _extract_api_key(headers, scope.get("query_string", b""))
            valid_keys = {k for k in (effective_key, admin_key) if k}
            if not db_key and env_key:
                valid_keys.add(env_key)
            if not any(_keys_match(provided, candidate) for candidate in valid_keys):
                await _send_json(
                    send,
                    401,
                    {"detail": "Missing or invalid API key"},
                )
                return

        if user is None:
            if keys_configured:
                # 2) Machine caller with a valid key → service identity.
                # MCP is machine/API-key only — no dashboard session required.
                if path.startswith("/mcp"):
                    scope.setdefault("state", {})["user"] = service_admin_user()
                    await self.app(scope, receive, send)
                    return
                requested_role = (headers.get("x-aeo-role") or "admin").strip().lower()
                if requested_role == "viewer":
                    user = {
                        "user_id": "service-viewer",
                        "email": "viewer@local",
                        "role": "viewer",
                        "active": True,
                        "service": True,
                    }
                else:
                    user = service_admin_user()
            elif not (
                (settings.aeo_env or "").strip().lower() == "development"
                and settings.aeo_allow_anonymous
                and not settings.aeo_require_user_session
            ):
                await _send_json(
                    send,
                    401,
                    {"detail": "Authentication required"},
                )
                return
            else:
                # Isolated development only: AEO_ENV=development and AEO_ALLOW_ANONYMOUS=true.
                legacy = (headers.get("x-aeo-role") or "admin").strip().lower()
                if legacy == "viewer":
                    user = {
                        "user_id": "service-viewer",
                        "email": "viewer@local",
                        "role": "viewer",
                        "active": True,
                        "service": True,
                    }
                else:
                    user = service_admin_user()

        scope.setdefault("state", {})["user"] = user
        role = (user or {}).get("role") or "viewer"

        # 3) Admin surface: admin role only — sessions and key callers alike.
        if path.startswith(ADMIN_PATH_PREFIX) and role != "admin":
            await _send_json(send, 403, {"detail": "Admin role required"})
            return

        if mutation_forbidden_for_role(role, method, path):
            await _send_json(send, 403, {"detail": "Forbidden for role"})
            return

        await self.app(scope, receive, send)
