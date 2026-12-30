"""Regression coverage for the PR #1 security and demo-pipeline blockers."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings

INSTALL_TOKEN = "test-install-token-value"


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "blockers.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-blockers")
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_INSTALL_TOKEN", INSTALL_TOKEN)
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "true")
    monkeypatch.setenv("AEO_ALLOW_ANONYMOUS", "false")
    monkeypatch.setenv("AEO_ENV", "test")
    monkeypatch.delenv("AEO_BOOTSTRAP_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "")
    clear_settings_cache()
    get_settings.cache_clear()

    from aeo.api import app
    from aeo.auth_users import ensure_auth_tables
    from aeo.db import db_session, init_db, migrate_db
    from aeo.install_token import issue_install_token_if_needed
    from aeo.rate_limit import reset_for_tests

    reset_for_tests()
    init_db()
    migrate_db()
    with db_session() as conn:
        ensure_auth_tables(conn)
    issue_install_token_if_needed()
    with TestClient(app) as c:
        yield c
    reset_for_tests()
    clear_settings_cache()
    get_settings.cache_clear()


def _headers():
    return {"X-API-Key": "test-key-blockers"}


def test_setup_requires_install_token(client):
    denied = client.post(
        "/api/auth/setup",
        headers=_headers(),
        json={"email": "ops@example.com", "password": "NewSecurePass1", "install_token": "wrong-token"},
    )
    assert denied.status_code == 400
    ok = client.post(
        "/api/auth/setup",
        headers=_headers(),
        json={
            "email": "ops@example.com",
            "password": "NewSecurePass1",
            "install_token": INSTALL_TOKEN,
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["recovery_code"].startswith("OG-")
    assert len(ok.json()["recovery_code"]) >= 24


def test_concurrent_setup_creates_only_one_admin(client):
    results: list[int] = []

    def _attempt(email: str) -> None:
        resp = client.post(
            "/api/auth/setup",
            headers=_headers(),
            json={
                "email": email,
                "password": "NewSecurePass1",
                "install_token": INSTALL_TOKEN,
            },
        )
        results.append(resp.status_code)

    threads = [
        threading.Thread(target=_attempt, args=("one@example.com",)),
        threading.Thread(target=_attempt, args=("two@example.com",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(200) == 1
    assert all(code in {200, 400} for code in results)


def test_anonymous_access_denied_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "anon.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "")
    monkeypatch.setenv("AEO_ENV", "production")
    monkeypatch.setenv("AEO_ALLOW_ANONYMOUS", "true")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "false")
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db

    init_db()
    with TestClient(app) as c:
        assert c.get("/api/runs/active").status_code == 401
    clear_settings_cache()


def test_anonymous_allowed_only_in_explicit_development(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "dev.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "")
    monkeypatch.setenv("AEO_ENV", "development")
    monkeypatch.setenv("AEO_ALLOW_ANONYMOUS", "true")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "false")
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db

    init_db()
    with TestClient(app) as c:
        assert c.get("/api/runs/active").status_code == 200
    clear_settings_cache()


def test_untrusted_forwarded_for_does_not_bypass_rate_limit(client):
    last = None
    for i in range(10):
        last = client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": f"203.0.113.{i}", "X-Real-IP": f"203.0.113.{i}"},
            json={"email": "nobody@example.com", "password": "wrong-password"},
        )
    assert last is not None
    assert last.status_code == 429


def test_recovery_code_is_single_use(client):
    created = client.post(
        "/api/auth/setup",
        headers=_headers(),
        json={
            "email": "ops@example.com",
            "password": "NewSecurePass1",
            "install_token": INSTALL_TOKEN,
        },
    )
    code = created.json()["recovery_code"]
    first = client.post(
        "/api/auth/recovery",
        json={"recovery_code": code, "email": "rescue@example.com", "password": "RescuePass12"},
    )
    assert first.status_code == 200, first.text
    second = client.post(
        "/api/auth/recovery",
        json={"recovery_code": code, "email": "other@example.com", "password": "RescuePass12"},
    )
    assert second.status_code == 400


def test_openrouter_rejects_private_base_url():
    from aeo.openrouter_client import OpenRouterClient, OpenRouterError
    from aeo.ssrf import UnsafeUrlError

    client = OpenRouterClient(api_key="sk-test", base_url="http://127.0.0.1:9/v1")
    with pytest.raises((UnsafeUrlError, OpenRouterError)):
        import asyncio

        asyncio.run(client.chat_completion([{"role": "user", "content": "hi"}]))


def test_geo_audit_blocks_private_url():
    import asyncio

    from aeo.geo_audit import _audit_one

    result = asyncio.run(_audit_one("http://127.0.0.1/admin"))
    assert result["robots_status"] == "blocked"
    assert "SSRF" in result["summary"]


def test_ssrf_blocks_redirect_to_loopback(monkeypatch):
    from aeo.ssrf import UnsafeUrlError, fetch_public_url

    class FakeResponse:
        status_code = 302
        is_redirect = True
        headers = {"Location": "http://127.0.0.1/secret"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, headers=None, json=None, extensions=None):
            return FakeResponse()

    monkeypatch.setattr("aeo.ssrf.assert_public_http_url", lambda url: url)
    monkeypatch.setattr("aeo.ssrf.resolve_public_ips", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr("aeo.ssrf.httpx.Client", FakeClient)
    with pytest.raises(UnsafeUrlError):
        fetch_public_url("https://example.com/start")


@pytest.mark.asyncio
async def test_demo_pipeline_writes_synthetic_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "demo.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_DEMO_MODE", "true")
    monkeypatch.setenv("AEO_API_KEY", "test-key-demo")
    clear_settings_cache()
    from aeo.db import db_session, fetch_one, init_db, migrate_db
    from aeo.demo_seed import seed_demo_if_needed
    from aeo.run import run_pipeline

    init_db()
    migrate_db()
    seed_demo_if_needed()
    run_id = await run_pipeline(mode="all", manual=True, force=True)
    with db_session() as conn:
        serp = fetch_one(conn, "SELECT COUNT(*) AS n FROM serp_aio WHERE run_id = ?", (run_id,))
        llm = fetch_one(conn, "SELECT COUNT(*) AS n FROM llm_responses WHERE run_id = ?", (run_id,))
        run = fetch_one(conn, "SELECT status, cost_actual_usd FROM runs WHERE run_id = ?", (run_id,))
    assert serp and int(serp["n"]) >= 1
    assert llm and int(llm["n"]) >= 1
    assert run and run["status"] == "ok"
    assert float(run["cost_actual_usd"] or 0) == 0.0
    clear_settings_cache()


def test_demo_mode_blocks_paid_dataforseo_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "demo-guard.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_DEMO_MODE", "true")
    clear_settings_cache()
    from aeo.dfs_client import DataForSEOClient

    with pytest.raises(RuntimeError, match="Demo mode"):
        DataForSEOClient()
    clear_settings_cache()

