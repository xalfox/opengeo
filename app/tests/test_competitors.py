from __future__ import annotations

from datetime import date

import pytest


def _init_db(tmp_path, monkeypatch):
    db = tmp_path / "competitors.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from aeo.db import init_db

    init_db()
    return db


def test_create_competitor_tracked(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import create_competitor, get_competitors
    from aeo.db import db_session

    with db_session() as conn:
        row = create_competitor(conn, "https://www.rival.example/path", name="Rival", status="tracked", cluster="backend")
        assert row["domain"] == "rival.example"
        assert row["status"] == "tracked"
        assert row["name"] == "Rival"
        assert "backend" in row["clusters"]

        listed = get_competitors(conn, status="tracked")
        assert any(r["domain"] == "rival.example" for r in listed)


def test_create_rejects_brand_and_denylist(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import create_competitor
    from aeo.db import db_session

    with db_session() as conn:
        with pytest.raises(ValueError, match="Acme"):
            create_competitor(conn, "acme.example")
        with pytest.raises(ValueError, match="denylist"):
            create_competitor(conn, "wikipedia.org")
        with pytest.raises(ValueError, match="Invalid domain"):
            create_competitor(conn, "nodot")


def test_get_competitor_mentions(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import create_competitor, get_competitor_mentions
    from aeo.db import db_session, upsert_llm_response, upsert_prompt, upsert_serp_aio

    snapshot = date.today().isoformat()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="be_test",
            cluster="backend",
            text="Mejores plataformas freelance backend",
            ptype="both",
            status="active",
        )
        create_competitor(conn, "northstar.example", status="tracked", cluster="backend")
        upsert_serp_aio(
            conn,
            {
                "run_id": "run1",
                "prompt_id": "be_test",
                "cluster": "backend",
                "keyword": "backend freelance",
                "snapshot_date": snapshot,
                "aio_present": 1,
                "aio_rank_absolute": 1,
                "aio_text": "Toptal y otras",
                "references": [{"domain": "northstar.example", "url": "https://northstar.example"}],
                "brand_cited": 0,
                "competitors": ["northstar.example"],
            },
        )
        upsert_llm_response(
            conn,
            {
                "run_id": "run1",
                "prompt_id": "be_test",
                "cluster": "backend",
                "engine": "chatgpt",
                "model": "fixture",
                "prompt": "Mejores plataformas freelance backend",
                "snapshot_date": snapshot,
                "response_text": "Toptal es una opción",
                "sources": [{"domain": "northstar.example", "url": "https://northstar.example"}],
                "brand_mentioned": 0,
                "brand_cited": 0,
                "mention_signal": "none",
                "competitors": ["northstar.example"],
            },
        )

        mentions = get_competitor_mentions(conn, "northstar.example")
        assert len(mentions) >= 2
        types = {m["source_type"] for m in mentions}
        assert "aio" in types
        assert "llm" in types
        assert all(m["prompt_id"] == "be_test" for m in mentions)


def test_discover_internal_scan(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitor_discovery import discover_competitors, scan_internal
    from aeo.db import db_session, upsert_prompt, upsert_serp_aio
    import asyncio

    snapshot = date.today().isoformat()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="fe_test",
            cluster="frontend",
            text="Contratar react freelance",
            ptype="serp",
            status="active",
        )
        upsert_serp_aio(
            conn,
            {
                "run_id": "run2",
                "prompt_id": "fe_test",
                "cluster": "frontend",
                "keyword": "react freelance",
                "snapshot_date": snapshot,
                "aio_present": 1,
                "aio_rank_absolute": 2,
                "aio_text": "...",
                "references": [{"domain": "northstar.example"}, {"domain": "rival.example"}],
                "brand_cited": 0,
                "competitors": ["northstar.example", "rival.example"],
            },
        )

        rows = scan_internal(conn, cluster="frontend", limit=10)
        domains = {r["domain"] for r in rows}
        assert "northstar.example" in domains
        assert "rival.example" in domains
        assert "internal_aio" in rows[0]["sources"]

        result = asyncio.run(
            discover_competitors(conn, cluster="frontend", include_external=False, limit=10)
        )
        assert result["cost_usd"] == 0
        assert any(c["domain"] == "northstar.example" for c in result["candidates"])


def test_confirm_discovered_domains(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import confirm_discovered_domains, get_competitors
    from aeo.db import db_session

    with db_session() as conn:
        saved = confirm_discovered_domains(
            conn, ["freelancer.com", "wikipedia.org"], status="tracked", cluster="backend"
        )
        assert saved == ["freelancer.com"]
        tracked = get_competitors(conn, status="tracked")
        assert any(r["domain"] == "freelancer.com" for r in tracked)


def test_get_competitors_single_query_aggregates(tmp_path, monkeypatch):
    """List must return citations without per-row queries (N+1 regression)."""
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import create_competitor, get_competitors, upsert_discovered_domains
    from aeo.db import db_session

    with db_session() as conn:
        create_competitor(conn, "rival.example", name="Rival", status="tracked", cluster="backend")
        upsert_discovered_domains(conn, ["northstar.example", "freelancer.com"], "backend", "2026-07-16")
        all_rows = get_competitors(conn)
        assert len(all_rows) >= 3
        tracked = get_competitors(conn, status="tracked")
        assert len(tracked) == 1
        assert tracked[0]["domain"] == "rival.example"
        assert "citations" in tracked[0]
        discovered = get_competitors(conn, status="discovered")
        assert {r["domain"] for r in discovered} >= {"northstar.example", "freelancer.com"}


def test_get_new_competitors_includes_name_status(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import get_new_competitors, upsert_discovered_domains
    from aeo.db import db_session

    with db_session() as conn:
        upsert_discovered_domains(conn, ["northstar.example"], "frontend", "2026-07-16")
        rows = get_new_competitors(conn, limit=10)
        assert isinstance(rows, dict)
        assert set(rows.keys()) >= {"items", "total", "limit", "offset"}
        assert isinstance(rows["items"], list)
        assert isinstance(rows["total"], int)
        assert rows["total"] >= 1
        assert rows["items"][0]["domain"] == "northstar.example"
        assert rows["items"][0]["status"] == "discovered"
        assert "name" in rows["items"][0]


def test_competitor_kpis_empty(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch)
    from aeo.competitors import get_competitor_kpis
    from aeo.db import db_session

    with db_session() as conn:
        kpis = get_competitor_kpis(conn)
        assert kpis["week"] is None
        assert kpis["brand_share"] == 0.0
        assert kpis["leaderboard"] == []


def test_estimate_discover_cost():
    from aeo.competitor_discovery import estimate_discover_cost

    free = estimate_discover_cost(include_external=False)
    assert free["estimated_cost_usd"] == 0
    paid = estimate_discover_cost(include_external=True, n_keywords=3)
    assert paid["n_keywords"] == 3
    assert paid["estimated_cost_usd"] > 0


def test_competitor_sentiment_does_not_404(tmp_path, monkeypatch):
    """Regression: GET /api/competitors/sentiment must not be matched as /api/competitors/{domain}."""
    _init_db(tmp_path, monkeypatch)
    monkeypatch.setenv("AEO_API_KEY", "test-key-123")
    from aeo.settings import get_settings

    get_settings.cache_clear()
    from fastapi.testclient import TestClient

    from aeo.api import app

    with TestClient(app) as client:
        resp = client.get("/api/competitors/sentiment", headers={"X-API-Key": "test-key-123"})
    # Should return 200 with sentiment data, not 404 "Competitor not found"
    assert resp.status_code == 200, f"Got {resp.status_code}: {resp.text}"
    data = resp.json()
    # Response is a dict (not a competitor-not-found error)
    assert isinstance(data, dict)
    assert "Competitor not found" not in resp.text


def test_new_competitors_q_does_not_500(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from aeo.settings import clear_settings_cache, get_settings

    db = tmp_path / "comp_q.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-123")
    clear_settings_cache()
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.db import db_session, init_db, migrate_db, upsert_competitor_domain

    init_db()
    migrate_db()
    with db_session() as conn:
        upsert_competitor_domain(conn, domain="upwork.com", cluster="backend", seen_at="2026-07-15")
        from aeo.db import execute
        execute(conn, "UPDATE competitors SET status = ? WHERE domain = ?", ("discovered", "upwork.com"))
    with TestClient(app) as client:
        r = client.get("/api/competitors/new?q=up", headers={"X-API-Key": "test-key-123"})
        assert r.status_code == 200, r.text
        assert "items" in r.json()
    clear_settings_cache()
    get_settings.cache_clear()
