"""Admin configuration API tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "admin.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "api-key")
    monkeypatch.setenv("AEO_ADMIN_KEY", "admin-key")
    monkeypatch.setenv("DATAFORSEO_LOGIN", "")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "")
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db

    init_db()

    with TestClient(app) as c:
        yield c
    clear_settings_cache()


def test_admin_status_requires_api_key(client):
    resp = client.get("/api/admin/status")
    assert resp.status_code == 401


def test_admin_status_ok(client):
    resp = client.get("/api/admin/status", headers={"X-API-Key": "api-key"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["system"]["db_status"] == "connected"
    assert "costs" in data
    assert "dataforseo" in data


def test_admin_config_patch_requires_admin_key(client):
    resp = client.patch(
        "/api/admin/config",
        json={"monthly_budget_usd": 120},
        headers={"X-API-Key": "api-key"},
    )
    assert resp.status_code == 403


def test_admin_config_patch_with_admin_key(client):
    resp = client.patch(
        "/api/admin/config",
        json={"monthly_budget_usd": 120, "weekly_budget_eur": 30},
        headers={"X-Admin-Key": "admin-key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "monthly_budget_usd" in body["updated"]

    clear_settings_cache()
    settings = get_settings()
    assert settings.monthly_budget_usd == 120
    assert settings.weekly_budget_eur == 30


def test_admin_config_rejects_invalid_cron(client):
    resp = client.patch(
        "/api/admin/config",
        json={"run_cron_weekly": "not-a-cron"},
        headers={"X-Admin-Key": "admin-key"},
    )
    assert resp.status_code == 422


def test_admin_config_patch_weekly_cron(client, monkeypatch):
    monkeypatch.setattr(
        "aeo.schedule.reload_supercronic",
        lambda **kwargs: {"ok": True, "pid": 1, "killed_previous": False, "crontab": ""},
    )
    resp = client.patch(
        "/api/admin/config",
        json={
            "run_cron_weekly": "0 7 * * 1",
            "run_cron_monthly_primary": "0 7 28-31 * *",
            "run_cron_monthly_fallback": "0 7 1 * *",
        },
        headers={"X-Admin-Key": "admin-key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schedule_reloaded"] is True
    assert "run_cron_weekly" in body["updated"]

    from aeo.settings import clear_settings_cache, get_settings

    clear_settings_cache()
    settings = get_settings()
    assert settings.run_cron_weekly == "0 7 * * 1"


def test_schedule_gaps_endpoint(client):
    resp = client.get("/api/runs/schedule-gaps?weeks=2&months=1", headers={"X-API-Key": "api-key"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "gaps" in data
    assert "crons" in data
    assert "run_cron_weekly" in data["crons"]


def test_admin_config_snapshot_masks_secrets(client, monkeypatch):
    monkeypatch.setenv("DATAFORSEO_LOGIN", "user@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "secret-pass")
    clear_settings_cache()

    resp = client.get("/api/admin/config", headers={"X-API-Key": "api-key"})
    assert resp.status_code == 200
    cfg = resp.json()["config"]
    assert cfg["dataforseo_password"]["configured"] is True
    assert "value" not in cfg["dataforseo_password"]
    assert "@" in cfg["dataforseo_login"]["value"]
