"""Tests for unified citations report (own + competitor)."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "citations.db"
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


def _seed(conn):
    from aeo.db import (
        finish_run,
        insert_run,
        upsert_competitor_domain,
        upsert_llm_response,
        upsert_prompt,
        upsert_serp_aio,
    )

    upsert_prompt(conn, prompt_id="p1", cluster="backend", text="mejor freelance backend", ptype="both")
    upsert_prompt(conn, prompt_id="p2", cluster="frontend", text="plataforma freelancers", ptype="both")
    upsert_competitor_domain(conn, domain="rival.example", cluster="backend", seen_at="2026-07-15")
    # mark rival tracked
    from aeo.db import execute

    execute(conn, "UPDATE competitors SET status = ? WHERE domain = ?", ("tracked", "rival.example"))

    insert_run(conn, "run-jul", 2, mode="all", n_llm_planned=2)
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p1",
            "cluster": "backend",
            "keyword": "mejor freelance backend",
            "snapshot_date": "2026-07-15",
            "aio_present": 1,
            "brand_cited": 1,
            "references": [
                {
                    "domain": "acme.example",
                    "url": "https://acme.example/guide-backend",
                    "title": "Guide backend",
                },
                {"domain": "rival.example", "url": "https://rival.example/x", "title": "Rival"},
            ],
            "competitors": ["rival.example"],
        },
    )
    upsert_serp_aio(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p2",
            "cluster": "frontend",
            "keyword": "plataforma freelancers",
            "snapshot_date": "2026-07-15",
            "aio_present": 1,
            "brand_cited": 0,
            "references": [
                {"domain": "peer.example", "url": "https://peer.example/y", "title": "Peer"},
            ],
            "competitors": ["peer.example"],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p1",
            "cluster": "backend",
            "engine": "perplexity",
            "model": "sonar",
            "prompt": "mejor freelance backend",
            "snapshot_date": "2026-07-15",
            "response_text": "text",
            "sources": [
                {
                    "domain": "blog.acme.example",
                    "url": "https://blog.acme.example/post",
                    "title": "Blog post",
                }
            ],
            "brand_mentioned": 1,
            "brand_cited": 1,
            "mention_signal": "citation",
            "competitors": [],
        },
    )
    upsert_llm_response(
        conn,
        {
            "run_id": "run-jul",
            "prompt_id": "p2",
            "cluster": "frontend",
            "engine": "chatgpt",
            "model": "gpt-4o",
            "prompt": "plataforma freelancers",
            "snapshot_date": "2026-07-15",
            "response_text": "text",
            "sources": [],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    )
    finish_run(conn, "run-jul", status="ok", n_serp_calls=2, n_llm_calls=2)


def test_list_citations_ownership_own(conn):
    from aeo.citations import list_citations

    _seed(conn)
    result = list_citations(
        conn, grain="month", period="2026-07", ownership="own", limit=50
    )
    assert result["total"] >= 2
    assert all(i["ownership"] == "own" for i in result["items"])
    urls = {i.get("url") for i in result["items"]}
    assert "https://acme.example/guide-backend" in urls
    assert "https://blog.acme.example/post" in urls


def test_list_citations_q_normalizes_www(conn):
    from aeo.citations import list_citations

    _seed(conn)
    # Seed URL is https://acme.example/guide-backend (no www).
    # Query with www + scheme should still match after normalization.
    result = list_citations(
        conn,
        grain="month",
        period="2026-07",
        ownership="own",
        q="https://www.acme.example/",
        limit=50,
    )
    assert result["total"] >= 1
    assert any("acme.example" in (i.get("url") or "") for i in result["items"])


def test_list_citations_q_and_competitor(conn):
    from aeo.citations import list_citations

    _seed(conn)
    rival = list_citations(
        conn, grain="month", period="2026-07", ownership="competitor", q="rival", limit=50
    )
    assert rival["total"] >= 1
    assert all(i["ownership"] == "competitor" for i in rival["items"])
    assert any("rival" in (i.get("domain") or "") for i in rival["items"])
    assert rival["items"][0].get("competitor_status") == "tracked"


def test_citations_summary_kpis(conn):
    from aeo.citations import citations_summary

    _seed(conn)
    summary = citations_summary(conn, grain="month", period="2026-07")
    assert summary["owned_citation_count"] >= 2
    assert summary["competitor_citation_count"] >= 2
    assert summary["owned_unique_urls"] >= 2
    assert 0 <= summary["owned_citation_share"] <= 1
    assert isinstance(summary["insights"], list)
    assert summary["top_owned_urls"]


def test_citations_csv_header(conn):
    from aeo.citations import citations_csv

    _seed(conn)
    csv_text = citations_csv(
        conn, grain="month", period="2026-07", ownership="all", limit=100
    )
    header = csv_text.splitlines()[0]
    assert "url" in header
    assert "ownership" in header
    assert "prompt_id" in header
    assert "acme.example" in csv_text or "rival.example" in csv_text


def test_list_owned_citations_period_scoped(conn):
    from aeo.citations import list_owned_citations

    _seed(conn)
    jul = list_owned_citations(conn, limit=50, month="2026-07")
    assert len(jul) >= 2
    empty = list_owned_citations(conn, limit=50, month="2026-01")
    assert empty == []


def test_api_citations_endpoints(tmp_path, monkeypatch):
    """Smoke FastAPI routes for citations + CSV."""
    from fastapi.testclient import TestClient

    from aeo.settings import clear_settings_cache, get_settings

    db = tmp_path / "citations_api.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-citations")
    clear_settings_cache()
    get_settings.cache_clear()

    from aeo.api import app
    from aeo.db import db_session, init_db, migrate_db

    init_db()
    migrate_db()
    with db_session() as conn:
        _seed(conn)

    headers = {"X-API-Key": "test-key-citations"}
    with TestClient(app) as client:
        r = client.get("/api/citations?grain=month&period=2026-07&ownership=own", headers=headers)
        assert r.status_code == 200
        body = r.json()
        assert body["total"] >= 2
        assert all(i["ownership"] == "own" for i in body["items"])

        s = client.get("/api/citations/summary?grain=month&period=2026-07", headers=headers)
        assert s.status_code == 200
        assert s.json()["owned_citation_count"] >= 2

        csv_r = client.get("/api/citations/export.csv?grain=month&period=2026-07", headers=headers)
        assert csv_r.status_code == 200
        assert "text/csv" in csv_r.headers.get("content-type", "")
        assert csv_r.text.splitlines()[0].startswith("url,")

        owned = client.get("/api/attribution/owned?limit=20&month=2026-07", headers=headers)
        assert owned.status_code == 200
        assert owned.json()["total"] >= 2

    clear_settings_cache()
    get_settings.cache_clear()


def test_aggregate_domain_matches_citation_counts(conn):
    """Domain aggregate totals must match citation_counts_for_period (canonical SoV)."""
    from aeo.citations import aggregate_citations, citations_summary
    from aeo.sov import citation_counts_for_period

    _seed(conn)
    counts = citation_counts_for_period(conn, grain="month", period="2026-07")
    agg = aggregate_citations(conn, group="domain", grain="month", period="2026-07")
    summary = citations_summary(conn, grain="month", period="2026-07")
    assert agg["universe"] == counts["universe"]
    assert agg["owned_citation_count"] == counts["own"]
    assert summary["owned_citation_count"] == counts["own"]
    assert summary["total_citation_count"] == counts["universe"]
    assert "serp_own" in summary and "llm_own" in summary
    # Own domain row share uses universe denominator
    own_rows = [r for r in agg["items"] if r.get("ownership") == "own"]
    if own_rows and counts["universe"]:
        assert abs(own_rows[0]["share"] - counts["own"] / counts["universe"]) < 1e-9


def test_youtube_not_competitor_ownership(conn):
    from aeo.citations import _citation_ownership
    from aeo.db import upsert_serp_aio, insert_run, finish_run, upsert_prompt

    upsert_prompt(conn, prompt_id="pyt", cluster="backend", text="yt", ptype="both")
    assert _citation_ownership("youtube.com", "https://youtube.com/watch?v=1") == "other"
    assert _citation_ownership("trustpilot.com", "https://trustpilot.com/review/x") == "other"


def test_aggregate_url_own_matches_owned_count(conn):
    """URL Solo propias total_citations must equal canonical owned (sin URL fills gap)."""
    from aeo.citations import aggregate_citations

    _seed(conn)
    domain = aggregate_citations(
        conn, group="domain", grain="month", period="2026-07", ownership="own"
    )
    url = aggregate_citations(
        conn, group="url", grain="month", period="2026-07", ownership="own"
    )
    assert url["total_citations"] == domain["total_citations"]
    assert url["total_citations"] == url["owned_citation_count"]
    assert sum(int(i["citations"]) for i in url["items"]) <= url["total_citations"]
    # Pagination: offset page must not repeat page-0 keys
    page0 = aggregate_citations(
        conn, group="url", grain="month", period="2026-07", ownership="all", limit=1, offset=0
    )
    page1 = aggregate_citations(
        conn, group="url", grain="month", period="2026-07", ownership="all", limit=1, offset=1
    )
    if page0["total_groups"] > 1:
        assert page0["items"][0]["key"] != page1["items"][0]["key"]


def test_citations_summary_ownership_filter(conn):
    from aeo.citations import citations_summary

    _seed(conn)
    own = citations_summary(conn, grain="month", period="2026-07", ownership="own")
    assert own["ownership"] == "own"
    assert own["total_citation_count"] == own["owned_citation_count"]
    assert own["competitor_citation_count"] == 0
    assert own["top_competitor_domains"] == []
    comp = citations_summary(conn, grain="month", period="2026-07", ownership="competitor")
    assert comp["owned_citation_count"] == 0
    assert comp["top_owned_urls"] == []


def test_aggregate_exposes_total_alias(conn):
    from aeo.citations import aggregate_citations

    _seed(conn)
    agg = aggregate_citations(
        conn, group="url", grain="month", period="2026-07", ownership="all", limit=50, offset=0
    )
    assert agg["total"] == agg["total_groups"]
    assert isinstance(agg["total"], int)


def test_top_owned_urls_are_real_urls(conn):
    """Pieza propia must list URL rows, not the whole own domain aggregate."""
    from aeo.citations import citations_summary

    _seed(conn)
    summary = citations_summary(conn, grain="month", period="2026-07")
    owned = summary.get("top_owned_urls") or []
    if not owned:
        return
    top = owned[0]
    url = str(top.get("url") or "")
    assert url.startswith("http") or "/" in url
    assert url != "acme.example"
    # Domain-total hallucination was 262 on W41; synthetic seed is tiny.
    assert int(top.get("citations") or 0) < 50
