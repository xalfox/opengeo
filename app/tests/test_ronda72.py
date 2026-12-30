"""Ronda 7.2 — cache key, period_closed, blank opportunity type, prompt filters."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aeo.settings import clear_settings_cache, get_settings


def test_cache_key_normalizes_short_week():
    from aeo.report_cache import CACHE_VERSION, cache_key

    short = cache_key(grain="citations_summary", period="W41", cohort="d2_base", composition="lfl")
    iso = cache_key(
        grain="citations_summary", period="2026-W41", cohort="d2_base", composition="lfl"
    )
    assert short == iso
    assert short == f"{CACHE_VERSION}|citations_summary|2026-W41|d2_base|lfl"
    empty = cache_key(grain="citations_summary", period=None, cohort="d2_base", composition="lfl")
    assert empty.endswith("|citations_summary||d2_base|lfl")


def test_past_week_is_period_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "weeks.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    from aeo.canonical import resolve_display_period
    from aeo.db import db_session, init_db

    init_db()
    with db_session() as conn:
        for week in ("2026-W40", "2026-W41"):
            conn.execute(
                "INSERT INTO runs (run_id, status, started_at, finished_at, mode)"
                " VALUES (?, 'ok', '2026-10-01T00:00:00+00:00', '2026-10-08T00:00:00+00:00', 'all')",
                (week,),
            )
        past = resolve_display_period(conn, grain="week", period="2026-W40")
        current = resolve_display_period(conn, grain="week", period="W41")
        future = resolve_display_period(conn, grain="week", period="2026-W42")
    assert past["period"] == "2026-W40"
    assert past["period_closed"] is True
    assert current["period"] == "2026-W41"
    assert current["period_closed"] is True
    assert future["period_closed"] is False
    clear_settings_cache()


def test_blank_opportunity_type_is_retyped(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "ops.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    from aeo.db import db_session, init_db
    from aeo.opportunities import ensure_opportunities_table, opportunity_summary

    init_db()
    with db_session() as conn:
        ensure_opportunities_table(conn)
        conn.execute(
            "INSERT INTO opportunities (opportunity_id, prompt_id, engine, status,"
            " opportunity_type) VALUES (?, ?, ?, ?, ?)",
            ("blank", "p1", "chatgpt", "open", ""),
        )
        conn.execute(
            "INSERT INTO opportunities (opportunity_id, prompt_id, engine, status,"
            " opportunity_type) VALUES (?, ?, ?, ?, ?)",
            ("unk", "p2", "chatgpt", "open", "unknown"),
        )
        summary = opportunity_summary(conn)
        row = conn.execute(
            "SELECT opportunity_type FROM opportunities WHERE opportunity_id = 'blank'"
        ).fetchone()
    assert summary["by_type"].get("unknown") is None
    assert summary["by_type"].get("gap_visibilidad") == 2
    assert row[0] == "gap_visibilidad"
    clear_settings_cache()


def test_geo_audit_summary_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "geo.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    from aeo.db import db_session, init_db
    from aeo.geo_audit import geo_audit_summary

    init_db()
    with db_session() as conn:
        summary = geo_audit_summary(conn)
    assert summary["urls"] == 0
    assert summary["audited_at"] is None
    clear_settings_cache()


@pytest.fixture
def prompts_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "prompts72.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("AEO_API_KEY", "test-key-ronda72")
    get_settings.cache_clear()
    from aeo.api import app
    from aeo.db import db_session, init_db, upsert_prompt

    init_db()
    with db_session() as conn:
        upsert_prompt(
            conn,
            prompt_id="p_serp",
            cluster="backend",
            text="prompt serp",
            ptype="serp",
            status="active",
            source="manual",
        )
        upsert_prompt(
            conn,
            prompt_id="p_chat",
            cluster="backend",
            text="prompt chat",
            ptype="chat",
            status="active",
            source="manual",
        )
        upsert_prompt(
            conn,
            prompt_id="p_old",
            cluster="backend",
            text="prompt archived",
            ptype="both",
            status="archived",
            source="manual",
        )
        conn.execute("UPDATE prompts SET created_at = '2026-09-01T00:00:00+00:00'")
    with TestClient(app) as client:
        client.headers.update({"X-API-Key": "test-key-ronda72"})
        yield client
    get_settings.cache_clear()


def test_prompts_page_filters_type_on_server(prompts_client: TestClient):
    resp = prompts_client.get("/api/prompts?status=active&type=chat&limit=100")
    assert resp.status_code == 200, resp.text
    listed = resp.json()
    assert listed["total"] == 1
    assert listed["items"][0]["prompt_id"] == "p_chat"
    assert listed["by_type"]["serp"] == 1
    assert listed["by_type"]["chat"] == 1
    assert listed["archived"] == 1
    archived = prompts_client.get("/api/prompts?status=archived&limit=100").json()
    assert archived["total"] == 1
    assert archived["items"][0]["prompt_id"] == "p_old"
