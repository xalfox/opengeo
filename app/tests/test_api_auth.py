"""Auth (Bearer + X-API-Key) and MCP surface tests."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from aeo.settings import get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "auth.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-123")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.db import init_db

    init_db()

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def test_health_open_without_key(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "mcp" in resp.json()["features"]


def test_api_rejects_missing_key(client):
    resp = client.get("/api/runs/active")
    assert resp.status_code == 401


def test_api_rejects_wrong_key(client):
    resp = client.get("/api/runs/active", headers={"X-API-Key": "wrong"})
    assert resp.status_code == 401


def test_api_accepts_valid_key(client):
    resp = client.get("/api/runs/active", headers={"X-API-Key": "test-key-123"})
    assert resp.status_code == 200


def test_api_accepts_bearer(client):
    resp = client.get(
        "/api/runs/active",
        headers={"Authorization": "Bearer test-key-123"},
    )
    assert resp.status_code == 200


def test_viewer_role_blocks_mutations(client):
    resp = client.post(
        "/api/runs/estimate",
        headers={"X-API-Key": "test-key-123", "X-AEO-Role": "viewer"},
        json={"mode": "serp", "scope": "all"},
    )
    assert resp.status_code == 403


def test_docs_gated_too(client):
    assert client.get("/openapi.json").status_code == 401


def test_meta_integration(client):
    resp = client.get(
        "/api/meta/integration",
        headers={"Authorization": "Bearer test-key-123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mcp"]["read_only"] is True
    assert body["mcp"]["path"] == "/mcp"
    assert len(body["mcp"]["tools"]) >= 20
    assert any(e["path"] == "/api/kpis" for e in body["rest"]["read"])
    assert "cursor_mcp" in body["snippets"]


def test_mcp_rejects_without_key(client):
    resp = client.post(
        "/mcp",
        headers={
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
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
    )
    assert resp.status_code == 401


def test_mcp_initialize_with_bearer(client):
    resp = client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer test-key-123",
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
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
    )
    assert resp.status_code == 200
    # Streamable HTTP may return SSE or JSON
    text = resp.text
    assert "result" in text or "serverInfo" in text or "jsonrpc" in text


def test_open_when_key_unset(tmp_path, monkeypatch):
    db = tmp_path / "open.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "")
    monkeypatch.setenv("AEO_ALLOW_ANONYMOUS", "false")
    monkeypatch.setenv("AEO_REQUIRE_USER_SESSION", "true")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.db import init_db

    init_db()

    with TestClient(app) as c:
        assert c.get("/api/runs/active").status_code == 401
    get_settings.cache_clear()


def test_mcp_get_health_tool(tmp_path, monkeypatch):
    db = tmp_path / "health-tool.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "")
    get_settings.cache_clear()
    from aeo.db import init_db
    from aeo.mcp_server import get_health

    init_db()
    payload = json.loads(get_health())
    assert payload["status"] == "ok"
    assert "mcp" in payload["features"]
    get_settings.cache_clear()


def test_mcp_get_kpis_tool(tmp_path, monkeypatch):
    db = tmp_path / "kpis.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "")
    get_settings.cache_clear()
    from aeo.db import init_db
    from aeo.mcp_server import get_kpis

    init_db()
    payload = json.loads(get_kpis(latest_run=True))
    assert isinstance(payload, dict)
    get_settings.cache_clear()
