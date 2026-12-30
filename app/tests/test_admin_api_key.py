"""Admin API key create / save / export."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "apikey.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "env-api-key-123456")
    monkeypatch.setenv("AEO_ADMIN_KEY", "admin-key")
    clear_settings_cache()
    from aeo.api import app
    from aeo.db import init_db

    init_db()
    with TestClient(app) as c:
        yield c
    clear_settings_cache()


def test_api_key_status_requires_admin(client):
    resp = client.get("/api/admin/secrets/api-key", headers={"X-API-Key": "env-api-key-123456"})
    assert resp.status_code == 403


def test_generate_save_export_api_key(client):
    headers = {"X-Admin-Key": "admin-key"}
    status = client.get("/api/admin/secrets/api-key", headers=headers)
    assert status.status_code == 200
    assert status.json()["configured"] is True
    assert status.json()["source"] == "env"

    created = client.post(
        "/api/admin/secrets/api-key",
        headers=headers,
        json={"generate": True},
    )
    assert created.status_code == 200
    body = created.json()
    assert body["status"] == "ok"
    assert body["generated"] is True
    assert len(body["api_key"]) >= 16
    new_key = body["api_key"]

    clear_settings_cache()
    assert get_settings().aeo_api_key == new_key

    exported = client.get("/api/admin/secrets/api-key/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["api_key"] == new_key
    assert exported.json()["source"] == "db"

    from aeo.db import db_session, fetch_all

    with db_session() as conn:
        audits = fetch_all(
            conn,
            "SELECT action, detail FROM audit_log WHERE action = 'config.api_key_export'",
        )
    assert audits
    assert new_key not in str(audits[-1]["detail"])

    # Rotation invalidates the previous env key immediately.
    assert client.get("/api/runs/active", headers={"X-API-Key": "env-api-key-123456"}).status_code == 401
    assert client.get("/api/runs/active", headers={"X-API-Key": new_key}).status_code == 200


def test_save_pasted_api_key(client):
    headers = {"X-Admin-Key": "admin-key"}
    pasted = "pasted-api-key-abcdef12"
    resp = client.post(
        "/api/admin/secrets/api-key",
        headers=headers,
        json={"api_key": pasted},
    )
    assert resp.status_code == 200
    assert resp.json()["api_key"] == pasted
    clear_settings_cache()
    assert get_settings().aeo_api_key == pasted
