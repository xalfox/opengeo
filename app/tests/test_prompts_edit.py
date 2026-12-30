"""Prompt PATCH and bulk-type API tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "prompts_edit.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-prompts")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.db import db_session, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="p_serp",
            cluster="backend",
            text="prompt serp only for hiring",
            ptype="serp",
            status="active",
            source="manual",
        )
        upsert_prompt(
            conn,
            prompt_id="p_chat",
            cluster="backend",
            text="prompt chat only for hiring",
            ptype="chat",
            status="candidate",
            source="manual",
        )
        upsert_prompt(
            conn,
            prompt_id="p_both",
            cluster="backend",
            text="prompt both channels hiring",
            ptype="both",
            status="active",
            source="manual",
        )
        conn.execute("UPDATE prompts SET created_at = '2026-09-01T00:00:00+00:00'")

    with TestClient(app) as c:
        c.headers.update({"X-API-Key": "test-key-prompts"})
        yield c
    get_settings.cache_clear()


def test_patch_prompt_type(client):
    resp = client.patch("/api/prompts/p_serp", json={"type": "both"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["prompt"]["type"] == "both"
    assert body["prompt"]["text"].startswith("prompt serp")


def test_patch_prompt_text_and_cluster_null(client):
    resp = client.patch(
        "/api/prompts/p_serp",
        json={"text": "updated hiring question text", "cluster": None},
    )
    assert resp.status_code == 200
    prompt = resp.json()["prompt"]
    assert prompt["text"] == "updated hiring question text"
    assert not prompt.get("cluster")


def test_patch_prompt_not_found(client):
    resp = client.patch("/api/prompts/missing", json={"type": "chat"})
    assert resp.status_code == 404


def test_patch_prompt_empty_body(client):
    resp = client.patch("/api/prompts/p_serp", json={})
    assert resp.status_code == 422


def test_bulk_type_updates_and_reports_missing(client):
    resp = client.post(
        "/api/prompts/bulk-type",
        json={"prompt_ids": ["p_serp", "p_both", "nope"], "type": "chat"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["updated"] == 2
    assert body["missing"] == ["nope"]
    assert body["type"] == "chat"

    listed = client.get("/api/prompts?status=active").json()
    by_id = {p["prompt_id"]: p for p in listed}
    assert by_id["p_serp"]["type"] == "chat"
    assert by_id["p_both"]["type"] == "chat"
