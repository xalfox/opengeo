"""User auth + hybrid RBAC tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "auth_users.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-123")
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "false")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "adminpass1")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.auth_users import bootstrap_admin_if_needed, ensure_auth_tables
    from aeo.db import db_session, init_db

    init_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
    bootstrap_admin_if_needed()

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def _headers(**extra):
    h = {"X-API-Key": "test-key-123"}
    h.update(extra)
    return h


def test_login_and_me(client):
    resp = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "admin@example.com", "password": "adminpass1"},
    )
    assert resp.status_code == 200
    assert resp.json()["user"]["role"] == "admin"
    assert "aeo_session" in resp.cookies

    me = client.get("/api/auth/me", headers=_headers())
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "admin@example.com"


def test_login_rejects_wrong_password(client):
    resp = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "admin@example.com", "password": "wrongpass1"},
    )
    assert resp.status_code == 401


def test_login_rejects_foreign_domain_user(client):
    # Create via service admin (API key, no session)
    create = client.post(
        "/api/admin/users",
        headers=_headers(),
        json={
            "email": "spy@evil.com",
            "password": "password1",
            "role": "viewer",
        },
    )
    assert create.status_code == 400


def test_viewer_can_patch_opportunity_not_start_run(client):
    # Create viewer
    created = client.post(
        "/api/admin/users",
        headers=_headers(),
        json={
            "email": "viewer@example.com",
            "password": "viewerpass1",
            "role": "viewer",
        },
    )
    assert created.status_code == 200

    login = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "viewer@example.com", "password": "viewerpass1"},
    )
    assert login.status_code == 200

    # Seed an opportunity as service (logout first so we use service admin)
    client.post("/api/auth/logout", headers=_headers())
    opp = client.post(
        "/api/opportunities",
        headers=_headers(),
        json={
            "prompt_id": "p1",
            "engine": "google_aio",
            "status": "open",
            "title": "Test opp",
        },
    )
    assert opp.status_code == 200
    opp_id = opp.json()["opportunity"]["opportunity_id"]

    # Login as viewer again
    client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "viewer@example.com", "password": "viewerpass1"},
    )

    patch = client.patch(
        f"/api/opportunities/{opp_id}",
        headers=_headers(),
        json={"status": "in_progress", "notes": "working"},
    )
    assert patch.status_code == 200

    forbid = client.post(
        "/api/runs/estimate",
        headers=_headers(),
        json={"mode": "all"},
    )
    assert forbid.status_code == 403

    gen = client.post(
        "/api/opportunities/generate",
        headers=_headers(),
        json={},
    )
    assert gen.status_code == 403


def test_legacy_viewer_header_hybrid(client):
    """X-AEO-Role: viewer without session keeps hybrid allowlist."""
    opp = client.post(
        "/api/opportunities",
        headers=_headers(**{"X-AEO-Role": "viewer"}),
        json={
            "prompt_id": "p2",
            "engine": "chatgpt",
            "status": "open",
            "title": "Viewer create",
        },
    )
    assert opp.status_code == 200

    blocked = client.post(
        "/api/prompts",
        headers=_headers(**{"X-AEO-Role": "viewer"}),
        json={"text": "hola mundo test prompt", "type": "serp", "cluster": "x"},
    )
    assert blocked.status_code == 403


def test_require_user_session(tmp_path, monkeypatch):
    db = tmp_path / "strict.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-123")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "true")
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "adminpass1")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.auth_users import bootstrap_admin_if_needed, ensure_auth_tables
    from aeo.db import db_session, init_db

    init_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
    bootstrap_admin_if_needed()
    with TestClient(app) as c:
        # Ronda 7 · R1: sessionless + keyless is always denied…
        denied = c.get("/api/runs/active")
        assert denied.status_code == 401

        # …while a valid API key alone authenticates machine callers
        # (x-aeo-service header accepted but no longer required).
        ok = c.get("/api/runs/active", headers=_headers())
        assert ok.status_code == 200

        ok_svc = c.get("/api/runs/active", headers=_headers(**{"X-AEO-Service": "1"}))
        assert ok_svc.status_code == 200

        login = c.post(
            "/api/auth/login",
            headers=_headers(),
            json={"email": "admin@example.com", "password": "adminpass1"},
        )
        assert login.status_code == 200
        me = c.get("/api/auth/me", headers=_headers())
        assert me.status_code == 200
    get_settings.cache_clear()
