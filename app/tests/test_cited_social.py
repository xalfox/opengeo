"""Regression: /api/citations/social must not query nonexistent llm_responses columns."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "social.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


def test_cited_social_no_500(conn):
    from aeo.db import finish_run, insert_run, upsert_llm_response, upsert_prompt
    from aeo.source_types import cited_social

    upsert_prompt(conn, prompt_id="p1", cluster="backend", text="q", ptype="both")
    insert_run(conn, "run-s", 1, mode="llm", n_llm_planned=1)
    upsert_llm_response(
        conn,
        {
            "run_id": "run-s",
            "prompt_id": "p1",
            "cluster": "backend",
            "engine": "perplexity",
            "model": "sonar",
            "prompt": "q",
            "snapshot_date": "2026-07-15",
            "response_text": "text",
            "sources": [
                {
                    "domain": "reddit.com",
                    "url": "https://reddit.com/r/freelance/1",
                    "title": "thread",
                },
                {
                    "domain": "youtube.com",
                    "url": "https://youtube.com/watch?v=abc",
                    "title": "vid",
                },
            ],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    )
    finish_run(conn, "run-s", status="ok", n_serp_calls=0, n_llm_calls=1)

    out = cited_social(conn, grain="month", period="2026-07")
    assert "reddit" in out and "youtube" in out
    assert any("reddit.com" in (r.get("url") or "") for r in out["reddit"])
    assert any("youtube.com" in (r.get("url") or "") for r in out["youtube"])


def test_api_citations_social_200(conn):
    from fastapi.testclient import TestClient

    from aeo.api import app
    from aeo.settings import clear_settings_cache, get_settings

    clear_settings_cache()
    client = TestClient(app)
    key = get_settings().aeo_api_key or "test"
    resp = client.get(
        "/api/citations/social?grain=week",
        headers={"X-API-Key": key} if key else {},
    )
    # May be empty but must not 500
    assert resp.status_code in (200, 401)
    if resp.status_code == 200:
        body = resp.json()
        assert "reddit" in body
        assert "youtube" in body
