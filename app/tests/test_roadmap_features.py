"""Tests for opportunities, reports markdown, and competitor WoW fields."""

from __future__ import annotations

import os

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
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


def test_opportunity_crud(conn):
    from aeo.opportunities import create_opportunity, list_opportunities, update_opportunity

    row = create_opportunity(
        conn,
        {
            "prompt_id": "p1",
            "engine": "google_aio",
            "cluster": "marketplace",
            "rival_domain": "example.com",
            "impact_score": 0.7,
            "opportunity_type": "gap_visibilidad",
            "title": "Gap marketplace",
            "action": "Cerrar gap",
        },
    )
    assert row["opportunity_id"]
    assert row["opportunity_type"] == "gap_visibilidad"
    listed = list_opportunities(conn, status="open", opportunity_type="gap_visibilidad")
    assert listed["total"] == 1
    updated = update_opportunity(
        conn, row["opportunity_id"], {"status": "in_progress", "owner": "seo", "title": "Gap v2"}
    )
    assert updated["status"] == "in_progress"
    assert updated["owner"] == "seo"
    assert updated["title"] == "Gap v2"


def test_weekly_markdown_renders(conn):
    from aeo.reports import render_weekly_markdown

    md = render_weekly_markdown(
        week="2026-W30",
        narrative={
            "headline": "Visibilidad 12% · Citation SoV 8% · Δ vis +1.0pp WoW",
            "wins": ["Citation SoV ▲ 1.0pp"],
            "losses": ["Visibilidad de marca ▼ 0.5pp"],
            "actions": ["Recuperar Visibilidad de marca (-0.5pp)"],
        },
        totals={
            "brand_visibility_rate": 0.12,
            "mention_share_of_voice": 0.2,
            "share_of_voice": 0.08,
            "classic_sov": 0.05,
            "aio_present_rate": 0.5,
            "serp_citation_rate": 0.1,
            "llm_mention_rate": 0.2,
            "llm_citation_rate": 0.05,
        },
        deltas={"brand_visibility_rate": -0.005, "share_of_voice": 0.01},
        movers={"gains": [{"prompt_id": "p1", "delta": 0.1}], "drops": []},
        owned=[{"url": "https://acme.example/x", "engine": "google_aio", "prompt_id": "p1"}],
    )
    assert "Resumen semanal AEO" in md
    assert "acme.example" in md
    assert "Gap vs rival" not in md
    assert "Visibilidad de marca" in md

def test_competitor_kpis_wow_keys(conn):
    from aeo.competitors import get_competitor_kpis

    kpis = get_competitor_kpis(conn)
    assert "brand_share_delta" in kpis
    assert "gap_pp_delta" in kpis
    assert "prev_week" in kpis


def test_bulk_competitor_status(conn):
    from aeo.competitors import bulk_update_competitor_status, create_competitor

    create_competitor(conn, "foo.example", status="discovered")
    create_competitor(conn, "bar.example", status="discovered")
    result = bulk_update_competitor_status(conn, ["foo.example", "bar.example"], status="tracked")
    assert len(result["updated"]) == 2
    assert result["status"] == "tracked"


def test_alerts_should_alert():
    from aeo.alerts import should_alert

    assert should_alert("error")
    assert should_alert("aborted_budget")
    assert should_alert("partial")
    assert not should_alert("ok")
