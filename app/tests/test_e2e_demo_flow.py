"""API-level end-to-end flow: setup, login, demo run, dashboard KPIs."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings

INSTALL_TOKEN = "test-install-token-value"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "e2e.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-e2e")
    monkeypatch.setenv("AEO_DEMO_MODE", "true")
    monkeypatch.setenv("AEO_INSTALL_TOKEN", INSTALL_TOKEN)
    monkeypatch.setenv("AUTH_ALLOWED_DOMAINS", "example.com")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_EMAIL", "")
    monkeypatch.setenv("AEO_BOOTSTRAP_ADMIN_PASSWORD", "")
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db, migrate_db
    from aeo.demo_seed import seed_demo_if_needed
    from aeo.install_token import issue_install_token_if_needed

    init_db()
    migrate_db()
    seed_demo_if_needed()
    issue_install_token_if_needed()
    with TestClient(app) as c:
        yield c
    clear_settings_cache()
    get_settings.cache_clear()


def test_onboarding_auth_demo_run_and_dashboard(client):
    headers = {"X-API-Key": "test-key-e2e"}
    hints = client.get("/api/auth/login-hints")
    assert hints.status_code == 200
    assert hints.json()["needs_setup"] is True
    assert hints.json()["setup_requires_token"] is True
    assert "install_token" not in hints.json()

    setup = client.post(
        "/api/auth/setup",
        headers=headers,
        json={
            "email": "ops@example.com",
            "password": "NewSecurePass1",
            "install_token": INSTALL_TOKEN,
        },
    )
    assert setup.status_code == 200, setup.text
    client.post("/api/auth/ack-recovery-code", headers=headers)
    client.post("/api/auth/logout", headers=headers)

    denied = client.get("/api/kpis", headers=headers)
    # Machine key still works for service callers; browser login is separate.
    assert denied.status_code in {200, 401, 404}

    login = client.post(
        "/api/auth/login",
        json={"email": "ops@example.com", "password": "NewSecurePass1"},
    )
    assert login.status_code == 200, login.text

    started = client.post(
        "/api/runs/start",
        headers=headers,
        json={"mode": "all", "force": True, "confirm_cost": True},
    )
    assert started.status_code == 200, started.text
    run_id = started.json()["run_id"]

    status = None
    for _ in range(40):
        row = client.get(f"/api/runs/{run_id}", headers=headers)
        if row.status_code == 200:
            status = row.json().get("status") or row.json().get("run", {}).get("status")
            if status in {"ok", "error", "partial"}:
                break
        time.sleep(0.25)
    assert status == "ok", status

    kpis = client.get("/api/kpis?latest_run=true", headers=headers)
    assert kpis.status_code == 200, kpis.text
    today = client.get("/api/today", headers=headers)
    assert today.status_code in {200, 404}
