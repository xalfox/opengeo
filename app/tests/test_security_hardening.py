"""Auth leaks, rate limits, SSRF guards, mock provider, metric labels."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "security.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-security")
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "adminpass12")
    clear_settings_cache()
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.auth_users import bootstrap_admin_if_needed, ensure_auth_tables
    from aeo.db import db_session, init_db
    from aeo.rate_limit import reset_for_tests

    reset_for_tests()
    init_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
    bootstrap_admin_if_needed()
    with TestClient(app) as c:
        yield c
    reset_for_tests()
    clear_settings_cache()
    get_settings.cache_clear()


def test_login_hints_public_payload_has_no_secrets(client):
    body = client.get("/api/auth/login-hints").json()
    blob = str(body).lower()
    assert "adminpass" not in blob
    assert "recovery_code" not in body
    assert "default_password" not in body
    assert "og-" not in blob


def test_login_rate_limit(client):
    last = None
    for _ in range(10):
        last = client.post(
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "wrong-password"},
        )
    assert last is not None
    assert last.status_code == 429


def test_ssrf_blocks_loopback():
    from aeo.ssrf import UnsafeUrlError, assert_public_http_url

    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("http://127.0.0.1/secret")
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("http://localhost/admin")
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("file:///etc/passwd")


@pytest.mark.asyncio
async def test_mock_provider_is_labeled_demo():
    from aeo.providers.mock import MockProvider

    obs = await MockProvider().fetch_observation(
        prompt="what is geo", engine="chatgpt", market_id="es"
    )
    assert obs.demo is True
    assert obs.observed is False
    assert obs.cost_usd == 0.0


def test_metric_definitions_distinguish_estimates(client):
    body = client.get("/api/metrics/definitions", headers={"X-API-Key": "test-key-security"}).json()
    kinds = {item["id"]: item["kind"] for item in body["metrics"]}
    assert kinds["brand_visibility"] == "observed"
    assert kinds["forecast"] == "estimated"
    assert kinds["opportunity_score"] == "estimated"


def test_providers_catalog(client):
    body = client.get("/api/providers", headers={"X-API-Key": "test-key-security"}).json()
    ids = {item["id"] for item in body["providers"]}
    assert ids == {"dataforseo", "mock"}
