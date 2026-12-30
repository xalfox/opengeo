"""Ronda 7 · R1 — route-walk auth test.

Walks EVERY registered /api/* route and asserts the auth contract:
  - anonymous (no cookie, no key) → 401 everywhere except the public set
    (/health, GET /api/share/*, /api/auth/login|logout, GSC OAuth callback);
  - non-admin session → 403 on /api/admin/*;
  - admin session → 200 on admin reads;
  - machine callers with the master key keep working (MCP included),
    key + viewer role → 403 on /api/admin/*.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache

API_KEY = "walk-test-key-123"
ADMIN_KEY = "walk-test-admin-key"

# Paths that must NEVER require session or API key.
def _is_public(path: str) -> bool:
    return (
        path == "/api/health"
        or path in {
            "/api/auth/login",
            "/api/auth/logout",
            "/api/auth/login-hints",
            "/api/auth/recovery",
            "/api/auth/setup",
        }
        or path.startswith("/api/share/")
    )


def _api_paths(app) -> list[str]:
    paths: set[str] = set()
    for route in app.routes:
        p = getattr(route, "path", None)
        if not p or not p.startswith("/api/"):
            continue
        p = re.sub(r"\{[^}]+\}", "x", p)
        paths.add(p)
    return sorted(paths)


def _admin_paths(paths: list[str]) -> list[str]:
    return [p for p in paths if p.startswith("/api/admin/") and not _is_public(p)]


@pytest.fixture
def clients(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "walk.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", API_KEY)
    monkeypatch.setenv("AEO_ADMIN_KEY", ADMIN_KEY)
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db, db_session
    from aeo.auth_users import create_user, ensure_auth_tables

    init_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
        create_user(conn, email="admin@example.com", password="admin-pass-1", role="admin", active=True)
        create_user(conn, email="viewer@example.com", password="viewer-pass-1", role="viewer", active=True)

    # Single entered client keeps the app lifespan (and the MCP streamable
    # manager) alive; the other clients share the app but manage only cookies.
    anon = TestClient(app)
    anon.__enter__()
    viewer = TestClient(app)
    admin = TestClient(app)
    try:
        assert viewer.post("/api/auth/login", json={"email": "viewer@example.com", "password": "viewer-pass-1"}).status_code == 200
        assert admin.post("/api/auth/login", json={"email": "admin@example.com", "password": "admin-pass-1"}).status_code == 200
        yield {"anon": anon, "viewer": viewer, "admin": admin}
    finally:
        anon.__exit__(None, None, None)
    clear_settings_cache()


def test_every_api_route_401_anonymous(clients):
    anon = clients["anon"]
    from aeo.api import app

    paths = [p for p in _api_paths(app) if not _is_public(p)]
    assert paths, "no /api/ routes discovered — walk is broken"
    leaks = []
    for p in paths:
        resp = anon.get(p)
        if resp.status_code != 401:
            leaks.append((p, resp.status_code))
    assert not leaks, f"routes reachable without session/key: {leaks}"


def test_admin_routes_403_for_viewer_session(clients):
    from aeo.api import app

    viewer = clients["viewer"]
    leaks = []
    for p in _admin_paths(_api_paths(app)):
        resp = viewer.get(p)
        if resp.status_code != 403:
            leaks.append((p, resp.status_code))
    assert not leaks, f"admin routes not gated for viewer role: {leaks}"


def test_viewer_session_reads_non_admin(clients):
    viewer = clients["viewer"]
    assert viewer.get("/api/runs/active").status_code == 200
    assert viewer.get("/api/today").status_code in (200, 404, 422, 504)


def test_admin_session_reads_admin(clients):
    admin = clients["admin"]
    assert admin.get("/api/admin/status").status_code == 200
    assert admin.get("/api/admin/users").status_code == 200


def test_master_key_machine_caller_still_works(clients):
    anon = clients["anon"]
    h = {"X-API-Key": API_KEY}
    assert anon.get("/api/runs/active", headers=h).status_code == 200
    assert anon.get("/api/admin/status", headers=h).status_code == 200
    # Stricter admin-key semantics at route level are unchanged:
    assert anon.get("/api/admin/secrets/api-key", headers=h).status_code == 403
    assert anon.get("/api/admin/secrets/api-key", headers={"X-Admin-Key": ADMIN_KEY}).status_code == 200


def test_master_key_with_viewer_role_403_on_admin(clients):
    anon = clients["anon"]
    resp = anon.get("/api/admin/users", headers={"X-API-Key": API_KEY, "X-AEO-Role": "viewer"})
    assert resp.status_code == 403


def test_share_token_public(clients):
    resp = clients["anon"].get("/api/share/does-not-exist-token")
    assert resp.status_code != 401  # 404 expected — token is the capability


def test_login_logout_open(clients):
    anon = clients["anon"]
    bad = anon.post("/api/auth/login", json={"email": "admin@example.com", "password": "nope"})
    assert bad.status_code in (400, 401, 422)
    assert "API key" not in bad.text
    assert anon.post("/api/auth/logout").status_code in (200, 400, 401, 422)


def test_health_open(clients):
    # "/health" (interno, smoke) y "/api/health" (externo vía proxy) deben
    # ser públicos: los monitores de uptime no llevan credenciales.
    assert clients["anon"].get("/health").status_code == 200
    assert clients["anon"].get("/api/health").status_code == 200


def test_mcp_initialize_with_key_untouched(clients):
    resp = clients["anon"].post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "walk", "version": "0"},
            },
        },
    )
    assert resp.status_code == 200
    assert resp.status_code != 401
    assert "result" in resp.text or "serverInfo" in resp.text
