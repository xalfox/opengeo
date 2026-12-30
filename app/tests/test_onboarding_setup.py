"""Phased admin onboarding: first-admin setup, credentials, brand, recovery."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "onboarding.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-onboard")
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "false")
    monkeypatch.delenv("AEO_BOOTSTRAP_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "")
    monkeypatch.delenv("AEO_RECOVERY_CODE", raising=False)
    clear_settings_cache()
    get_settings.cache_clear()

    from aeo.api import app
    from aeo.auth_users import bootstrap_admin_if_needed, ensure_auth_tables
    from aeo.db import db_session, init_db
    from aeo.markets import ensure_market_schema
    from aeo.rate_limit import reset_for_tests

    reset_for_tests()
    init_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
        ensure_market_schema(conn)
    assert bootstrap_admin_if_needed() is None

    with TestClient(app) as c:
        yield c
    clear_settings_cache()
    get_settings.cache_clear()
    reset_for_tests()


def _headers():
    return {"X-API-Key": "test-key-onboard"}


def _setup(c: TestClient, email: str = "ops@example.com", password: str = "NewSecurePass1"):
    resp = c.post(
        "/api/auth/setup",
        headers=_headers(),
        json={"email": email, "password": password, "install_token": "test-install-token-value"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_login_hints_never_leak_secrets(client):
    hints = client.get("/api/auth/login-hints")
    assert hints.status_code == 200
    body = hints.json()
    assert body["needs_setup"] is True
    assert body["prefill_defaults"] is False
    assert "default_password" not in body
    assert "recovery_code" not in body
    assert "email" not in body


def test_setup_creates_first_admin_once(client):
    created = _setup(client)
    assert created["user"]["email"] == "ops@example.com"
    assert created["user"]["must_change_password"] is False
    assert created.get("recovery_code")
    hints = client.get("/api/auth/login-hints").json()
    assert hints["needs_setup"] is False
    assert "recovery_code" not in hints
    again = client.post(
        "/api/auth/setup",
        headers=_headers(),
        json={
            "email": "other@example.com",
            "password": "AnotherPass1",
            "install_token": "test-install-token-value",
        },
    )
    assert again.status_code == 400


def test_change_credentials_persists_and_issues_recovery(client):
    created = _setup(client, email="admin@example.com", password="BootstrapPass1")
    old_code = created["recovery_code"]
    changed = client.post(
        "/api/auth/change-credentials",
        headers=_headers(),
        json={
            "current_password": "BootstrapPass1",
            "email": "ops@example.com",
            "password": "NewerSecure1",
        },
    )
    assert changed.status_code == 200
    payload = changed.json()
    assert payload["user"]["email"] == "ops@example.com"
    assert payload.get("recovery_code")
    assert payload["recovery_code"] != old_code
    me = client.get("/api/auth/me", headers=_headers())
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "ops@example.com"

    client.post("/api/auth/logout", headers=_headers())
    bad = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "admin@example.com", "password": "BootstrapPass1"},
    )
    assert bad.status_code == 401
    good = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "ops@example.com", "password": "NewerSecure1"},
    )
    assert good.status_code == 200


def test_recovery_resets_admin_without_email(client):
    created = _setup(client)
    code = created["recovery_code"]
    changed = client.post(
        "/api/auth/change-credentials",
        headers=_headers(),
        json={
            "current_password": "NewSecurePass1",
            "email": "ops@example.com",
            "password": "ChangedPass12",
        },
    )
    new_code = changed.json()["recovery_code"]
    client.post("/api/auth/logout", headers=_headers())

    stale = client.post(
        "/api/auth/recovery",
        json={
            "recovery_code": code,
            "email": "rescue@example.com",
            "password": "RescuePass12",
        },
    )
    assert stale.status_code == 400

    recovered = client.post(
        "/api/auth/recovery",
        json={
            "recovery_code": new_code,
            "email": "rescue@example.com",
            "password": "RescuePass12",
        },
    )
    assert recovered.status_code == 200
    assert recovered.json()["user"]["email"] == "rescue@example.com"
    assert recovered.json().get("recovery_code")

    login = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "rescue@example.com", "password": "RescuePass12"},
    )
    assert login.status_code == 200


def test_change_credentials_allows_new_domain(client):
    _setup(client)
    changed = client.post(
        "/api/auth/change-credentials",
        headers=_headers(),
        json={
            "current_password": "NewSecurePass1",
            "email": "owner@acme.test",
            "password": "AcmeSecure1",
        },
    )
    assert changed.status_code == 200
    assert changed.json()["user"]["email"] == "owner@acme.test"
    client.post("/api/auth/logout", headers=_headers())
    login = client.post(
        "/api/auth/login",
        headers=_headers(),
        json={"email": "owner@acme.test", "password": "AcmeSecure1"},
    )
    assert login.status_code == 200


def test_setup_status_incomplete_then_brand(client):
    _setup(client)
    status = client.get("/api/admin/setup-status", headers=_headers())
    assert status.status_code == 200
    body = status.json()
    assert body["complete"] is False
    assert body["steps"]["credentials"] is True
    assert body["steps"]["brand"] is False
    assert body["steps"]["market"] is False

    brand = client.patch(
        "/api/admin/brand",
        headers=_headers(),
        json={"name": "OpenGeo Co", "domain": "opengeo.test", "brand_id": "opengeo"},
    )
    assert brand.status_code == 200
    assert brand.json()["brand"]["domain"] == "opengeo.test"
    assert brand.json()["brand"]["setup_confirmed_at"]

    from aeo.disambiguation import owned_domain, brand_name

    assert owned_domain() == "opengeo.test"
    assert brand_name() == "OpenGeo Co"

    market = client.patch(
        "/api/admin/markets/base",
        headers=_headers(),
        json={
            "label": "España",
            "country_iso": "ES",
            "language_code": "es",
            "language_name": "Spanish",
            "location_name": "Spain",
            "location_code": 2724,
        },
    )
    assert market.status_code == 200
    assert market.json()["market"]["setup_confirmed_at"]

    status3 = client.get("/api/admin/setup-status", headers=_headers()).json()
    assert status3["steps"]["brand"] is True
    assert status3["steps"]["market"] is True
    assert status3["steps"]["competitors"] is False
    assert status3["steps"]["dfs"] is False


def test_login_hints_is_public(client):
    resp = client.get("/api/auth/login-hints")
    assert resp.status_code == 200


def test_schema_seed_does_not_restore_placeholder_brand(client):
    _setup(client)
    brand = client.patch(
        "/api/admin/brand",
        headers=_headers(),
        json={"name": "OpenGeo Co", "domain": "opengeo.test", "brand_id": "opengeo"},
    )
    assert brand.status_code == 200

    from aeo.db import db_session, fetch_all
    from aeo.markets import _MARKET_SCHEMA_READY, ensure_market_schema

    _MARKET_SCHEMA_READY.clear()
    with db_session() as conn:
        ensure_market_schema(conn)
        ids = [row["brand_id"] for row in fetch_all(conn, "SELECT brand_id FROM brands")]
    assert ids == ["opengeo"]
