"""Ronda 7.3: schema guard, competitors split, cold citations, monthly actual, GEO estimate."""

from __future__ import annotations

import pytest
from fastapi import HTTPException


def _ephemeral(tmp_path, monkeypatch, name: str):
    monkeypatch.setenv("DB_PATH", str(tmp_path / name))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from aeo.settings import clear_settings_cache

    clear_settings_cache()
    from aeo.db import init_db, migrate_db

    init_db()
    migrate_db()
    return clear_settings_cache


def test_payload_missing_llm_denominator_is_stale():
    from aeo.report_cache import payload_has_required_keys

    assert payload_has_required_keys("week", {"kpis": {}, "period": "2026-W41"}) is False
    assert payload_has_required_keys("today", {"llm_denominator": None, "kpis": {}}) is False
    # `snapshot` became required for week/month (cache invalidation of pre-fresh-data reports).
    assert (
        payload_has_required_keys("week", {"llm_denominator": {"measured": 52, "eligible": 158}})
        is False
    )
    assert payload_has_required_keys(
        "week",
        {"llm_denominator": {"measured": 52, "eligible": 158}, "snapshot": {"run_id": "r1"}},
    )
    assert payload_has_required_keys("clusters", {"period": "2026-W41"}) is False
    assert payload_has_required_keys("clusters", {"items": []}) is True
    assert payload_has_required_keys("kpis", {"ok": True}) is True


def test_startup_rebuilds_cache_missing_llm_denominator(tmp_path, monkeypatch):
    clear = _ephemeral(tmp_path, monkeypatch, "stale.db")
    from aeo.api import _warm_reports_on_startup
    from aeo.db import db_session
    from aeo.report_cache import (
        cache_key,
        ensure_cache_version,
        load_cached_report,
        load_today_digest,
        store_cached_report,
        store_today_digest,
    )

    stale = {"kpis": {"totals": {}}, "period": "2026-W41"}
    with db_session() as conn:
        assert ensure_cache_version(conn) is True
        store_cached_report(
            conn,
            cache_key(grain="week", period=None, cohort="d2_base", composition="lfl"),
            stale,
        )
        store_cached_report(
            conn,
            cache_key(grain="week_share", period=None, cohort="d2_base", composition="lfl"),
            stale,
        )
        store_today_digest(conn, stale)

    calls = {"n": 0}
    fresh = {"llm_denominator": {"measured": 52, "eligible": 158, "catalog": 424}}

    def fake_refresh() -> None:
        calls["n"] += 1
        with db_session() as conn:
            store_cached_report(
                conn,
                cache_key(grain="week", period=None, cohort="d2_base", composition="lfl"),
                fresh,
            )
            store_cached_report(
                conn,
                cache_key(grain="week_share", period=None, cohort="d2_base", composition="lfl"),
                fresh,
            )
            store_today_digest(conn, fresh)

    monkeypatch.setattr("aeo.report_cache.refresh_derived_reports", fake_refresh)
    with db_session() as conn:
        assert ensure_cache_version(conn) is False
    _warm_reports_on_startup()
    assert calls["n"] == 1
    with db_session() as conn:
        row = load_cached_report(
            conn, cache_key(grain="week", period=None, cohort="d2_base", composition="lfl")
        )
        today = load_today_digest(conn)
    assert row is not None and row["llm_denominator"]["measured"] == 52
    assert today is not None and today["llm_denominator"]["eligible"] == 158
    clear()


def test_citations_summary_cold_sends_retry_after(tmp_path, monkeypatch):
    clear = _ephemeral(tmp_path, monkeypatch, "cold.db")
    monkeypatch.setattr("aeo.report_cache.spawn_cached_build", lambda **_kwargs: None)
    from aeo.api import api_citations_summary

    with pytest.raises(HTTPException) as exc:
        api_citations_summary(grain="week", period="2026-W39")
    assert exc.value.status_code == 504
    assert exc.value.headers is not None
    assert exc.value.headers.get("Retry-After") == "3"
    assert "calcul" in str(exc.value.detail)
    clear()


def test_competitors_default_is_tracked_plus_summary(tmp_path, monkeypatch):
    clear = _ephemeral(tmp_path, monkeypatch, "comp.db")
    from aeo.api import api_competitors, api_competitors_discovered
    from aeo.competitors import create_competitor, upsert_discovered_domains
    from aeo.db import db_session

    with db_session() as conn:
        create_competitor(conn, "rival.example", name="Rival", status="tracked", cluster="backend")
        upsert_discovered_domains(conn, ["northstar.example", "freelancer.com"], "backend", "2026-07-16")

    body = api_competitors()
    assert isinstance(body, dict)
    domains = {row["domain"] for row in body["tracked"]}
    assert "rival.example" in domains
    assert "northstar.example" not in domains
    assert body["summary"]["tracked_count"] >= 1
    assert body["summary"]["discovered_count"] >= 2

    page = api_competitors_discovered(page=1, limit=1)
    assert page["page"] == 1
    assert page["limit"] == 1
    assert page["total"] >= 2
    assert len(page["items"]) == 1
    assert page["items"][0]["status"] == "discovered"
    clear()


def test_monthly_forecast_actual_uses_month_not_week(tmp_path, monkeypatch):
    clear = _ephemeral(tmp_path, monkeypatch, "forecast.db")

    def fake_kpis(_conn, week=None, month=None, cohort=None, **_kwargs):
        if month:
            return {
                "totals": {"share_of_voice": 0.037, "brand_visibility_rate": 0.134},
                "scope": "month",
                "month": month,
            }
        return {
            "totals": {"share_of_voice": 0.030, "brand_visibility_rate": 0.142},
            "scope": "week",
            "week": week,
        }

    monkeypatch.setattr("aeo.sov.get_global_kpis", fake_kpis)
    monkeypatch.setattr(
        "aeo.forecast.get_own_kpi_spark_series",
        lambda *_a, **_k: {
            "share_of_voice": [0.03, 0.031],
            "brand_visibility_rate": [0.14, 0.141],
        },
    )
    from aeo.db import db_session
    from aeo.forecast import build_executive_forecast

    with db_session() as conn:
        month = build_executive_forecast(
            conn, grain="month", period="2026-09", periods=8, horizon=3
        )
        week = build_executive_forecast(conn, grain="week", periods=8, horizon=4)
    assert month["grain"] == "month"
    assert month["actual"]["citation_sov"] == pytest.approx(0.037)
    assert month["actual"]["brand_visibility"] == pytest.approx(0.134)
    assert month["targets"]["citation_sov"] == pytest.approx(0.12)
    assert month["targets"]["brand_visibility"] == pytest.approx(0.25)
    assert month["targets"]["window_weeks"] == 8
    assert week["grain"] == "week"
    assert week["actual"]["citation_sov"] == pytest.approx(0.030)
    assert week["actual"]["brand_visibility"] == pytest.approx(0.142)
    clear()


def test_geo_audit_estimate_is_unpaid(tmp_path, monkeypatch):
    clear = _ephemeral(tmp_path, monkeypatch, "geo.db")
    from aeo.db import db_session
    from aeo.geo_audit import estimate_geo_audit

    with db_session() as conn:
        est = estimate_geo_audit(conn, limit=82)
    assert est["paid"] is False
    assert est["unit_cost_usd"] == 0
    assert est["estimated_cost_usd"] == 0
    assert est["cap"] == 82
    assert est["urls"] == 82
    assert est["batches"] == 82
    assert est["batch_size"] == 1
    assert est["last_audit_urls"] == 0
    clear()
