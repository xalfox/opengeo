"""Tests for opportunity summary/bulk and gap rival selection."""

from __future__ import annotations

import pytest


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    db_path = tmp_path / "opp_ux.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("OPP_LLM_ENRICH", "0")
    from aeo.db import db_session, init_db, migrate_db
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as c:
        yield c
    clear_settings_cache()


def test_opportunity_summary_and_bulk(conn):
    from aeo.opportunities import (
        bulk_update_opportunity_status,
        create_opportunity,
        opportunity_summary,
    )

    a = create_opportunity(
        conn,
        {
            "prompt_id": "p1",
            "engine": "google_aio",
            "status": "open",
            "impact_score": 0.8,
            "opportunity_type": "gap_visibilidad",
        },
    )
    b = create_opportunity(
        conn,
        {
            "prompt_id": "p2",
            "engine": "chatgpt",
            "status": "open",
            "impact_score": 0.4,
            "opportunity_type": "mejorar_contenido",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "p3",
            "engine": "gemini",
            "status": "done",
            "impact_score": 0.9,
            "opportunity_type": "gap_visibilidad",
        },
    )

    summary = opportunity_summary(conn)
    assert summary["open"] == 2
    assert summary["done"] == 1
    assert summary["resolved"] == 1
    assert summary["avg_impact_open"] == pytest.approx(0.6, abs=0.01)

    result = bulk_update_opportunity_status(
        conn, [a["opportunity_id"], b["opportunity_id"]], status="in_progress"
    )
    assert len(result["updated"]) == 2
    summary2 = opportunity_summary(conn)
    assert summary2["open"] == 0
    assert summary2["in_progress"] == 2


def test_pick_preferred_rival_tracked_over_discovered():
    from aeo.competitors import pick_preferred_rival

    candidates = [
        {"domain": "youtube.com", "share": 0.5},
        {"domain": "discovered-big.com", "share": 0.4},
        {"domain": "tracked-mid.com", "share": 0.25},
    ]
    excluded = {"youtube.com"}
    status = {
        "discovered-big.com": "discovered",
        "tracked-mid.com": "tracked",
    }
    domain, share, st = pick_preferred_rival(
        candidates, excluded=excluded, status_by_domain=status
    )
    assert domain == "tracked-mid.com"
    assert share == pytest.approx(0.25)
    assert st == "tracked"


def test_pick_preferred_rival_falls_back_to_discovered():
    from aeo.competitors import pick_preferred_rival

    candidates = [
        {"domain": "discovered-big.com", "share": 0.4},
        {"domain": "other.io", "share": 0.1},
    ]
    domain, share, st = pick_preferred_rival(
        candidates,
        excluded=set(),
        status_by_domain={"discovered-big.com": "discovered"},
    )
    assert domain == "discovered-big.com"
    assert st == "discovered"
    assert share == pytest.approx(0.4)


def test_gap_excluded_domains_config(conn):
    from aeo.settings import load_gap_excluded_domains
    from aeo.system_config import set_config_value

    set_config_value("gap_excluded_domains", ["example-extra.com"], conn=conn)
    excluded = load_gap_excluded_domains(conn)
    assert "example-extra.com" in excluded
    assert "youtube.com" in excluded  # from denylist file


def test_enrich_gap_rows_prefers_tracked(conn):
    from aeo.competitors import create_competitor
    from aeo.db import execute
    from aeo.sov import _enrich_gap_rows
    from aeo.sql_dialect import json_db_value

    create_competitor(conn, "tracked-rival.com", status="tracked")
    create_competitor(conn, "loud-discovered.com", status="discovered")

    execute(
        conn,
        """
        INSERT INTO prompts (prompt_id, text, cluster, status, type)
        VALUES ('px', 'test', 'c1', 'active', 'both')
        """,
    )
    execute(
        conn,
        """
        INSERT INTO runs (run_id, status, started_at)
        VALUES ('run-x', 'ok', '2026-01-01T00:00:00Z')
        """,
    )
    # Three citations for discovered, one for tracked — share favors discovered,
    # but pick_preferred_rival must still return tracked.
    for i, domain in enumerate(
        ["loud-discovered.com", "loud-discovered.com", "loud-discovered.com", "tracked-rival.com"]
    ):
        execute(
            conn,
            """
            INSERT INTO llm_responses (
              run_id, prompt_id, cluster, engine,
              brand_mentioned, brand_cited, sources_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-x",
                f"px{i}",
                "c1",
                "chatgpt",
                0,
                0,
                json_db_value([{"url": f"https://{domain}/p", "domain": domain}]),
            ),
        )

    rows = [
        {
            "week": "2026-W01",
            "cluster": "c1",
            "engine": "chatgpt",
            "presence_rate": 0.1,
            "prompts": 1,
            "prompts_visible": 0,
        }
    ]
    enriched = _enrich_gap_rows(conn, rows, threshold=0.3, run_id="run-x")
    assert enriched[0]["top_competitor"] == "tracked-rival.com"
    assert enriched[0]["top_competitor_status"] == "tracked"


def test_latest_run_filter_and_summary_meta(conn):
    from aeo.db import execute
    from aeo.opportunities import create_opportunity, list_opportunities, opportunity_summary

    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode)
        VALUES
          ('run-old', datetime('now', '-2 days'), datetime('now', '-2 days'), 'ok', 'all'),
          ('run-new', datetime('now'), datetime('now'), 'ok', 'all')
        """,
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "p-old",
            "engine": "google_aio",
            "status": "open",
            "impact_score": 0.5,
            "source_run_id": "run-old",
            "opportunity_type": "gap_visibilidad",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "p-new",
            "engine": "google_aio",
            "status": "open",
            "impact_score": 0.7,
            "source_run_id": "run-new",
            "opportunity_type": "cubrir_gap_rival",
            "notes": "Auto · effort=low",
        },
    )

    all_open = list_opportunities(conn, status="open")
    assert all_open["total"] == 2

    latest = list_opportunities(conn, status="open", latest_run=True)
    assert latest["total"] == 1
    assert latest["items"][0]["prompt_id"] == "p-new"
    assert latest["source_run_id"] == "run-new"

    summary = opportunity_summary(conn)
    assert summary["open"] == 2
    assert summary["open_latest_run"] == 1
    assert summary["open_older"] == 1
    assert summary["cadence"] == "after_each_ok_or_partial_run"
    assert summary["last_source_run_id"]

    summary_latest = opportunity_summary(conn, latest_run=True)
    assert summary_latest["open"] == 1
    assert "cubrir_gap_rival" in (summary_latest.get("by_type") or {})


def test_quick_wins_ranking(conn):
    from aeo.db import execute
    from aeo.opportunities import build_weekly_quick_wins, create_opportunity

    execute(
        conn,
        """
        INSERT INTO runs (run_id, started_at, finished_at, status, mode)
        VALUES ('run-qw', datetime('now'), datetime('now'), 'ok', 'all')
        """,
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "qw-high-effort",
            "engine": "google_aio",
            "status": "open",
            "impact_score": 0.9,
            "source_run_id": "run-qw",
            "opportunity_type": "pr_lb_medios",
            "notes": "effort=high",
            "title": "PR hard",
        },
    )
    create_opportunity(
        conn,
        {
            "prompt_id": "qw-low",
            "engine": "google_aio",
            "status": "open",
            "impact_score": 0.55,
            "source_run_id": "run-qw",
            "opportunity_type": "cubrir_gap_rival",
            "cited_url": "https://rival.com/x",
            "notes": "effort=low",
            "title": "Quick cover",
        },
    )
    pack = build_weekly_quick_wins(conn, limit=5)
    assert pack["total"] >= 1
    assert pack["source_run_id"] == "run-qw"
    assert pack["items"][0]["prompt_id"] == "qw-low"
    assert pack["items"][0].get("quick_win_score", 0) > 0
